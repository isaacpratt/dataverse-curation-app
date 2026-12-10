"""Last-open-dataset record (dv-y9ev).

The record is what lets a launch resume where the curator was. These tests
pin the round-trip and, above all, the guard: another instance or another
account must never restore a dataset the current token may not read.
"""

from __future__ import annotations

from pathlib import Path

from curation.storage import (
    clear_last_view,
    instance_key,
    last_view_for,
    read_last_view,
    token_fingerprint,
    write_last_view,
)

BASE = "https://demo.borealisdata.ca"
TOKEN = "token-one"


def _write(workspace: Path, **over: object) -> None:
    payload: dict[str, object] = {
        "base_url": BASE,
        "api_token": TOKEN,
        "persistent_id": "doi:10.5072/FK2/LAST",
        "page": "response",
        "section": "file_checks",
        "title": "A dataset",
    }
    payload.update(over)
    write_last_view(
        workspace,
        str(payload["base_url"]),
        str(payload["api_token"]),
        str(payload["persistent_id"]),
        str(payload["page"]),
        str(payload["section"]),
        str(payload["title"]),
    )


def test_round_trip(tmp_path: Path) -> None:
    _write(tmp_path)
    record = last_view_for(tmp_path, BASE, TOKEN)
    assert record is not None
    assert record["pid"] == "doi:10.5072/FK2/LAST"
    assert record["page"] == "response"
    assert record["section"] == "file_checks"
    assert record["title"] == "A dataset"
    assert record["updated_at"], "the record says when it was written"


def test_missing_record_is_none(tmp_path: Path) -> None:
    assert read_last_view(tmp_path) is None
    assert last_view_for(tmp_path, BASE, TOKEN) is None


def test_corrupt_record_is_none(tmp_path: Path) -> None:
    (tmp_path / "last_view.json").write_text("{not json", encoding="utf-8")
    assert read_last_view(tmp_path) is None
    assert last_view_for(tmp_path, BASE, TOKEN) is None


def test_pid_is_required(tmp_path: Path) -> None:
    _write(tmp_path, persistent_id="")
    assert read_last_view(tmp_path) is None


def test_unknown_page_falls_back_to_review(tmp_path: Path) -> None:
    _write(tmp_path, page="no-such-page")
    record = read_last_view(tmp_path)
    assert record is not None
    assert record["page"] == "review"


def test_other_instance_does_not_restore(tmp_path: Path) -> None:
    _write(tmp_path)
    assert last_view_for(tmp_path, "https://other.example.org", TOKEN) is None
    # ... and the same instance with a trailing slash still matches.
    assert last_view_for(tmp_path, BASE + "/", TOKEN) is not None


def test_other_token_does_not_restore(tmp_path: Path) -> None:
    _write(tmp_path)
    assert last_view_for(tmp_path, BASE, "token-two") is None
    # An anonymous session is a different account too.
    assert last_view_for(tmp_path, BASE, "") is None


def test_fingerprint_is_not_the_token(tmp_path: Path) -> None:
    _write(tmp_path)
    raw = (tmp_path / "last_view.json").read_text(encoding="utf-8")
    assert TOKEN not in raw, "the token itself must never be persisted"
    assert token_fingerprint(TOKEN) in raw
    assert token_fingerprint(TOKEN) != token_fingerprint("token-two")
    assert instance_key(BASE + "/") == instance_key(BASE)


def test_clear_removes_the_record(tmp_path: Path) -> None:
    _write(tmp_path)
    clear_last_view(tmp_path)
    assert read_last_view(tmp_path) is None
    clear_last_view(tmp_path)  # clearing twice is harmless
