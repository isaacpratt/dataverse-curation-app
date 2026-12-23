"""Dependency audit allowlist (dv-aax1)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from tools.audit.audit_deps import load_allowlist

TODAY = date(2026, 12, 23)


def _write(path: Path, entries: object) -> Path:
    path.write_text(json.dumps(entries), encoding="utf-8")
    return path


def _entry(**overrides: str) -> dict[str, str]:
    entry = {
        "id": "CVE-2026-137940",
        "package": "pillow",
        "reason": "no fixed release yet",
        "bead": "dv-aax1",
        "review_after": "2027-01-31",
    }
    entry.update(overrides)
    return entry


def test_missing_allowlist_file_is_empty(tmp_path: Path) -> None:
    assert load_allowlist(tmp_path / "absent.json", today=TODAY) == []


def test_valid_entry_is_returned(tmp_path: Path) -> None:
    path = _write(tmp_path / "allow.json", [_entry()])
    entries = load_allowlist(path, today=TODAY)
    assert [entry["id"] for entry in entries] == ["CVE-2026-137940"]
    assert entries[0]["package"] == "pillow"


def test_expired_entry_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path / "allow.json", [_entry(review_after="2026-12-22")])
    with pytest.raises(ValueError, match="expired"):
        load_allowlist(path, today=TODAY)


def test_entry_on_review_date_is_still_active(tmp_path: Path) -> None:
    path = _write(tmp_path / "allow.json", [_entry(review_after="2026-12-23")])
    assert len(load_allowlist(path, today=TODAY)) == 1


def test_entry_missing_a_field_is_rejected(tmp_path: Path) -> None:
    entry = _entry()
    del entry["reason"]
    path = _write(tmp_path / "allow.json", [entry])
    with pytest.raises(ValueError, match="missing reason"):
        load_allowlist(path, today=TODAY)


def test_non_list_and_bad_json_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="JSON list"):
        load_allowlist(_write(tmp_path / "allow.json", {"id": "x"}), today=TODAY)
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid JSON"):
        load_allowlist(bad, today=TODAY)
