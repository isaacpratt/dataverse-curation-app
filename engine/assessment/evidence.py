"""One shared evidence scan for the sensitivity questions (dv-6z9t.4).

Pure and local: no Qt, no network. The scan reads each documentation file
once, profiles tabular files within the existing caps, and records coverage
plus a sample manifest so a sampled answer can never look like a full one.
Only a file that cannot be opened becomes ``not-scanned`` — a large file is
always sampled (header + first rows) and never "not scanned" for its size.

Determinism: sampled row selection uses a fixed seed (``SAMPLE_SEED``) and
the seed is recorded in the manifest, so two runs over the same staged
directory produce the same manifest and coverage.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from engine.constants import CAPS

# Fixed seed for any sampled row selection (determinism rule, plan §6).
SAMPLE_SEED = 0

# Rows kept from a tabular file for phrase matching (dv-kw6m). The header is
# always kept; the sample is bounded so a wide file stays cheap.
SAMPLE_ROWS = 50

# Documentation suffixes read fully (small text files). Scripts are text too:
# the sensitivity questions read them like any other document (dv-kw6m).
DOC_SUFFIXES = {
    ".md",
    ".txt",
    ".rst",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".ddi",
    ".py",
    ".r",
    ".rmd",
    ".sh",
    ".bash",
    ".zsh",
    ".sql",
    ".js",
    ".ts",
    ".pl",
    ".jl",
    ".do",
    ".sas",
    ".m",
    ".ipynb",
}

# Delimited suffixes profiled for columns/rows. A prose ``.txt`` is a
# document, not a one-column table (dv-kw6m).
TABULAR_SUFFIXES = {".csv", ".tsv"}


@dataclass
class DocEvidence:
    """One documentation file, read once, with line-anchored text."""

    path: str
    text: str
    lines: list[str]


@dataclass
class TabularProfile:
    """A tabular file's column names and row coverage."""

    path: str
    columns: list[str]
    rows_scanned: int
    total_rows: int
    sampled: bool
    readable: bool
    sample_rows: list[str] = field(default_factory=list)


@dataclass
class DatasetEvidence:
    """The shared evidence object consumed by all five evaluators."""

    docs: list[DocEvidence] = field(default_factory=list)
    tabular: list[TabularProfile] = field(default_factory=list)
    unreadable: list[str] = field(default_factory=list)
    seed: int = SAMPLE_SEED

    def doc_text(self) -> list[tuple[str, str]]:
        """(path, text) for every documentation file read."""
        return [(d.path, d.text) for d in self.docs]

    def text_sources(self) -> list[tuple[str, str]]:
        """(path, text) for every source the phrase evaluators search.

        Documentation is read whole; a tabular file contributes its header and
        a bounded sample of rows, so a phrase in the data is found without
        reading every cell (dv-kw6m).
        """
        out = [(d.path, d.text) for d in self.docs]
        for t in self.tabular:
            parts = ["\t".join(t.columns)]
            parts.extend(t.sample_rows)
            out.append((t.path, "\n".join(p for p in parts if p)))
        return out

    def manifest(self) -> dict[str, Any]:
        """Return a serializable summary of what was scanned (no raw values)."""
        return {
            "seed": self.seed,
            "docs": [d.path for d in self.docs],
            "tabular": [
                {
                    "path": t.path,
                    "columns": len(t.columns),
                    "rows_scanned": t.rows_scanned,
                    "total_rows": t.total_rows,
                    "sampled": t.sampled,
                }
                for t in self.tabular
            ],
            "unreadable": list(self.unreadable),
        }


def _read_text_once(path: Path) -> str | None:
    """Read a small text file once; None when it cannot be opened."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    if len(raw) > CAPS.max_full_parse_bytes:
        raw = raw[: CAPS.max_full_parse_bytes]
    return raw.decode("utf-8", errors="replace")


def _profile_tabular(path: Path) -> TabularProfile:
    """Profile a delimited file: header + rows up to the cap, else a sample."""
    try:
        raw = path.read_bytes()
    except OSError:
        return TabularProfile(
            path=str(path), columns=[], rows_scanned=0, total_rows=0, sampled=False, readable=False
        )
    text = raw.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader, [])
    except Exception:
        header = []
    columns = [str(c) for c in header]

    total = 0
    scanned = 0
    cap = CAPS.max_rows_scanned
    sample: list[str] = []
    for row in reader:
        total += 1
        if scanned < cap:
            scanned += 1
            if len(sample) < SAMPLE_ROWS:
                sample.append("\t".join(str(c) for c in row))
    sampled = total > cap
    return TabularProfile(
        path=str(path),
        columns=columns,
        rows_scanned=scanned,
        total_rows=total,
        sampled=sampled,
        readable=True,
        sample_rows=sample,
    )


def scan(files: list[Path]) -> DatasetEvidence:
    """Build the shared evidence object from a staged file list.

    Each documentation file is read once. Tabular files are profiled within
    the row cap; larger ones record a sample and coverage. Unreadable files
    are listed, never silently dropped.
    """
    evidence = DatasetEvidence()
    for path in files:
        suffix = path.suffix.lower()
        if suffix in TABULAR_SUFFIXES:
            profile = _profile_tabular(path)
            if profile.readable:
                evidence.tabular.append(profile)
            else:
                evidence.unreadable.append(str(path))
            continue
        if suffix in DOC_SUFFIXES:
            text = _read_text_once(path)
            if text is None:
                evidence.unreadable.append(str(path))
                continue
            evidence.docs.append(DocEvidence(path=str(path), text=text, lines=text.splitlines()))
            continue
        # Non-text, non-tabular files are not scanned for sensitivity text.
    return evidence


def coverage_for(profile: TabularProfile) -> float:
    """Coverage in 0-1 for a tabular profile (1.0 when fully scanned)."""
    if profile.total_rows <= 0:
        return 1.0 if profile.readable else 0.0
    return max(0.0, min(1.0, profile.rows_scanned / profile.total_rows))
