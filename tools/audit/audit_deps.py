"""Vulnerability scan of the locked dependency set (CI + poe audit).

Exports the exact locked resolution (uv.lock, dev group included) to a
throwaway requirements file and runs pip-audit against OSV. Exits with
pip-audit's status, so CI fails when an advisory exists. Deliberately
local/OSV-based: no telemetry, no PyPI JSON round trip.

Policy: fail on any known advisory. The only exception is an explicit,
time-boxed entry in ``audit_allowlist.json`` for an advisory with no fixed
release yet: each entry names its package, reason, tracking bead and a
``review_after`` date the tool refuses to pass once reached, so an
exception cannot quietly become permanent. Findings are never silenced
wholesale.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ALLOWLIST_PATH = ROOT / "tools" / "audit" / "audit_allowlist.json"
_REQUIRED_FIELDS = ("id", "package", "reason", "bead", "review_after")


def run(cmd: list[str], **kw: Any) -> subprocess.CompletedProcess[str]:
    """Run a subprocess and capture output without raising."""
    return subprocess.run(cmd, capture_output=True, text=True, check=False, **kw)


def load_allowlist(
    path: Path = ALLOWLIST_PATH, *, today: date | None = None
) -> list[dict[str, str]]:
    """Return validated allowlist entries; raise ValueError when invalid or expired."""
    if not path.exists():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"allowlist is not valid JSON: {exc}") from exc
    if not isinstance(raw, list):
        raise ValueError("allowlist must be a JSON list of entries")
    today = today or date.today()
    entries: list[dict[str, str]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ValueError("allowlist entries must be JSON objects")
        missing = [field for field in _REQUIRED_FIELDS if not str(entry.get(field) or "").strip()]
        if missing:
            raise ValueError(f"allowlist entry missing {', '.join(missing)}: {entry!r}")
        try:
            review_after = date.fromisoformat(str(entry["review_after"]))
        except ValueError as exc:
            raise ValueError(f"allowlist entry {entry['id']} has a bad review_after date") from exc
        if today > review_after:
            raise ValueError(
                f"allowlist entry {entry['id']} expired on {review_after}; "
                "re-review and remove or renew it"
            )
        entries.append({field: str(entry[field]) for field in _REQUIRED_FIELDS})
    return entries


def main() -> int:
    """Export uv.lock and run pip-audit against OSV; exit code of pip-audit."""
    try:
        allowlisted = load_allowlist()
    except (OSError, ValueError) as exc:
        print(f"audit: {exc}", file=sys.stderr)
        return 2
    ignore_args: list[str] = []
    for entry in allowlisted:
        print(f"audit: allowlisted {entry['id']} ({entry['package']}): {entry['reason']}")
        ignore_args.extend(["--ignore-vuln", entry["id"]])
    export = run(
        [
            "uv",
            "export",
            "--locked",
            "--all-groups",
            "--format",
            "requirements-txt",
            "--no-emit-project",
            "--no-hashes",
        ],
        cwd=ROOT,
    )
    if export.returncode != 0:
        print(export.stdout)
        print(export.stderr, file=sys.stderr)
        print("audit: uv export failed", file=sys.stderr)
        return 2

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", prefix="requirements-audit-", delete=False, encoding="utf-8"
    ) as fh:
        fh.write(export.stdout)
        req = Path(fh.name)

    audit = run(
        [
            "uvx",
            "--from",
            "pip-audit",
            "pip-audit",
            "-s",
            "osv",
            "--progress-spinner",
            "off",
            *ignore_args,
            "-r",
            str(req),
        ],
        cwd=ROOT,
    )
    print(audit.stdout.rstrip())
    if audit.stderr:
        print(audit.stderr, file=sys.stderr)
    try:
        req.unlink()
    except OSError:
        pass
    return audit.returncode


if __name__ == "__main__":
    sys.exit(main())
