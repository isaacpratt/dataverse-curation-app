"""Deterministic scoring for the sensitivity questions (dv-6z9t.5).

Pure functions: no Qt, no I/O. A ``Signal`` is one weighted observation with
a source; ``score_signals`` applies coverage and authority, clamps to 0-100,
maps to a fixed band, and assembles a rationale that lists every indicator.
The same signals always produce the same assessment, and no raw value is
stored — only the indicator label, source and weight.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from engine.assessment.lexicons import (
    AUTHORITY_DOCS,
    AUTHORITY_FILENAME,
    AUTHORITY_METADATA,
    Q1_NEGATIVE,
    Q1_POSITIVE,
    Q2_DOCS,
    Q2_GOVERNANCE,
    Q2_STRONG,
    Q4_CONSENT,
    Q4_LEGACY_IRB,
    Q4_NONE,
    Q4_PROTOCOL,
    Q4_REB,
    Q4_WAIVED,
    Q5_COLUMN_FRAGMENTS,
    Q5_COLUMN_NAME,
    Q5_PII_FINDING,
    Q5_QUASI_IDENTIFIER,
)

# Fixed bands (plan §4). ``not-scanned`` is not a score band; ``incomplete``
# is a structural state a question reports instead of a score (dv-be01).
BAND_LIKELY_NO = "likely-no"
BAND_MAYBE = "maybe"
BAND_LIKELY_YES = "likely-yes"
BAND_NOT_SCANNED = "not-scanned"
BAND_INCOMPLETE = "incomplete"

# Source kinds -> authority.
SOURCE_AUTHORITY: dict[str, float] = {
    "metadata": AUTHORITY_METADATA,
    "docs": AUTHORITY_DOCS,
    "filename": AUTHORITY_FILENAME,
}


@dataclass(frozen=True)
class Signal:
    """One weighted observation, with its source and indicator label."""

    indicator: str
    source: str
    weight: int
    source_kind: str = "docs"


@dataclass
class Assessment:
    """The scored outcome for one question."""

    score: int
    band: str
    basis: int
    rationale: str
    evidence: list[dict[str, Any]] = field(default_factory=list)


def band_for(score: int) -> str:
    """Map a 0-100 score to its fixed band (plan §4)."""
    if score < 40:
        return BAND_LIKELY_NO
    if score < 75:
        return BAND_MAYBE
    return BAND_LIKELY_YES


def score_signals(
    signals: list[Signal],
    *,
    coverage: float = 1.0,
    scanned_note: str = "",
) -> Assessment:
    """Score one question's signals.

    ``raw = sum(weights)``, ``score = clamp(0, 100, round(raw * coverage))``,
    ``basis = round(100 * coverage * authority)`` where authority is the
    strongest source kind present. With no signals the score is 0 (Likely no)
    and the rationale names what was scanned.
    """
    coverage = max(0.0, min(1.0, float(coverage)))
    raw = sum(s.weight for s in signals)
    score = max(0, min(100, round(raw * coverage)))

    authority = 0.0
    for s in signals:
        authority = max(authority, SOURCE_AUTHORITY.get(s.source_kind, AUTHORITY_DOCS))
    if not signals:
        # No signal: basis reflects that nothing was found, not a source.
        authority = AUTHORITY_DOCS
    basis = round(100 * coverage * authority)

    evidence = [{"indicator": s.indicator, "source": s.source, "weight": s.weight} for s in signals]
    rationale = _rationale(score, band_for(score), signals, scanned_note)
    return Assessment(
        score=score,
        band=band_for(score),
        basis=basis,
        rationale=rationale,
        evidence=evidence,
    )


def _rationale(score: int, band: str, signals: list[Signal], scanned_note: str) -> str:
    label = {
        BAND_LIKELY_NO: "Likely no",
        BAND_MAYBE: "Maybe - review",
        BAND_LIKELY_YES: "Likely yes",
    }.get(band, band)
    head = f"{score}% {label}"
    if not signals:
        tail = (
            f"no matching indicator in scanned sources ({scanned_note})"
            if scanned_note
            else "no matching indicator in scanned sources"
        )
        return f"{head}. {tail}."
    parts = "; ".join(f"{s.indicator} ({s.source}, {s.weight:+d})" for s in signals)
    return f"{head}. Indicators: {parts}."


# --- phrase matching -------------------------------------------------------


def _compile(
    table: tuple[tuple[int, tuple[str, ...]], ...],
) -> tuple[tuple[int, re.Pattern[str]], ...]:
    out: list[tuple[int, re.Pattern[str]]] = []
    for weight, phrases in table:
        alts = "|".join(re.escape(p) for p in phrases)
        out.append((weight, re.compile(rf"\b(?:{alts})\b", re.IGNORECASE)))
    return tuple(out)


_Q1_POS = _compile(Q1_POSITIVE)
_Q1_NEG = _compile(Q1_NEGATIVE)
_Q2_STRONG = _compile(Q2_STRONG)
_Q2_DOCS = _compile(Q2_DOCS)
_Q2_GOV = _compile(Q2_GOVERNANCE)
_Q4_REB = _compile(Q4_REB)
_Q4_CONSENT = _compile(Q4_CONSENT)
_Q4_IRB = _compile(Q4_LEGACY_IRB)
_Q4_PROTOCOL = _compile(Q4_PROTOCOL)
_Q4_WAIVED = _compile(Q4_WAIVED)
_Q4_NONE = _compile(Q4_NONE)


def _first_match(
    text: str, table: tuple[tuple[int, re.Pattern[str]], ...]
) -> tuple[int, str] | None:
    """Return (weight, matched phrase) for the first matching rule, or None."""
    for weight, pattern in table:
        m = pattern.search(text)
        if m:
            return weight, m.group(0)
    return None


def phrase_signals(
    text: str,
    table: tuple[tuple[int, tuple[str, ...]], ...],
    *,
    source: str,
    indicator: str,
    source_kind: str = "docs",
) -> list[Signal]:
    """One signal for a phrase table, or [] when nothing matches."""
    compiled = _compile(table)
    hit = _first_match(text, compiled)
    if hit is None:
        return []
    weight, _phrase = hit
    return [Signal(indicator=indicator, source=source, weight=weight, source_kind=source_kind)]


def q1_signals(text: str, *, source: str, source_kind: str = "docs") -> list[Signal]:
    """Q1 positive/negative phrase signals for one source."""
    out: list[Signal] = []
    pos = _first_match(text, _Q1_POS)
    if pos:
        out.append(Signal("human-participants phrase", source, pos[0], source_kind))
    neg = _first_match(text, _Q1_NEG)
    if neg:
        out.append(Signal("synthetic/aggregate phrase", source, neg[0], source_kind))
    return out


def q2_signals(text: str, *, source: str, source_kind: str = "docs") -> list[Signal]:
    """Q2 strong/docs/governance phrase signals for one source."""
    out: list[Signal] = []
    strong = _first_match(text, _Q2_STRONG)
    if strong:
        out.append(Signal("Indigenous term", source, strong[0], source_kind))
    gov = _first_match(text, _Q2_GOV)
    if gov:
        out.append(Signal("Indigenous governance term", source, gov[0], source_kind))
    return out


def q4_signals(text: str, *, source: str, source_kind: str = "docs") -> list[Signal]:
    """Q4 REB/consent/legacy/protocol/waived/none phrase signals."""
    out: list[Signal] = []
    for table, indicator in (
        (_Q4_REB, "REB approval phrase"),
        (_Q4_CONSENT, "consent phrase"),
        (_Q4_IRB, "legacy IRB phrase"),
        (_Q4_PROTOCOL, "protocol number"),
        (_Q4_WAIVED, "waived/exempt phrase"),
        (_Q4_NONE, "no-consent phrase"),
    ):
        hit = _first_match(text, table)
        if hit:
            out.append(Signal(indicator, source, hit[0], source_kind))
    return out


def q5_column_signals(columns: list[str], *, source: str) -> list[Signal]:
    """Q5 column-name signals (one per matching fragment)."""
    out: list[Signal] = []
    for col in columns:
        low = str(col).lower()
        for frag in Q5_COLUMN_FRAGMENTS:
            if frag in low:
                out.append(Signal(f"column '{frag}'", source, Q5_COLUMN_NAME, "metadata"))
                break
    return out


def q5_structural_signals(
    *,
    pii_findings: int,
    quasi_identifier: bool,
    source: str,
) -> list[Signal]:
    """Q5 structural signals from the scan (counts/booleans, never values).

    No small-cell signal: cell frequencies never reach the engine, so Q5
    reports small-cell counting as not checked (questions.py) instead of
    scoring a fabricated absent/present boolean.
    """
    out: list[Signal] = []
    if pii_findings > 0:
        out.append(Signal("piigex/CA finding", source, Q5_PII_FINDING, "metadata"))
    if quasi_identifier:
        out.append(Signal("quasi-identifier tuple", source, Q5_QUASI_IDENTIFIER, "metadata"))
    return out
