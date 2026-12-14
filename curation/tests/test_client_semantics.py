"""Regression coverage for crawl accounting, cache identity, auth and refusals."""

import json
import time
from pathlib import Path
from typing import Any

import pytest
import requests

import curation.applog as applog
from curation.client import (
    DataverseClient,
    GuestbookRequired,
    classify_refusal,
    get_cached_allowed_labels,
    read_allowed_labels_cache,
    read_metadata_fields_cache,
    set_cached_allowed_labels,
    write_allowed_labels_cache,
    write_metadata_fields_cache,
)
from curation.download_manager import DownloadManager


def _response(status: int, message: str, url: str) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response.url = url
    response.encoding = "utf-8"
    response._content = json.dumps({"status": "ERROR", "message": message}).encode("utf-8")
    response._content_consumed = True
    response.headers["Content-Type"] = "application/json"
    return response


class _Session:
    def __init__(self, response: requests.Response) -> None:
        self.response = response
        self.get_calls: list[str] = []
        self.put_calls: list[str] = []

    def get(self, url: str, **kwargs: Any) -> requests.Response:
        self.get_calls.append(url)
        return self.response

    def put(self, url: str, **kwargs: Any) -> requests.Response:
        self.put_calls.append(url)
        return self.response

    def close(self) -> None:
        pass


def _client_with(response: requests.Response) -> DataverseClient:
    client = DataverseClient("https://demo.test", "token")
    client._session = _Session(response)  # type: ignore[assignment]
    return client


def _row(pid: str, draft: bool = False) -> dict[str, Any]:
    return {"persistent_id": pid, "has_draft": draft, "title": pid}


@pytest.fixture(autouse=True)
def _clear_log():
    applog.clear()
    yield
    applog.clear()


def _log_text() -> str:
    return "\n".join(applog.lines())


def _crawl(
    monkeypatch: pytest.MonkeyPatch,
    pages: dict[int, tuple[list[dict[str, Any]], int]],
    *,
    per_page: int = 2,
    max_pages: int = 5,
) -> tuple[list[dict[str, Any]], list[tuple[int, int, int]]]:
    client = DataverseClient("https://demo.test", "token")

    def fake_page(subtree: str = "", size: int = 100, start: int = 0):
        return pages.get(start, ([], 0))

    monkeypatch.setattr(client, "_search_page", fake_page)
    progress: list[tuple[int, int, int]] = []
    rows = client.list_draft_datasets(
        per_page=per_page,
        max_pages=max_pages,
        progress=lambda page, total, collected: progress.append((page, total, collected)),
    )
    return rows, progress


def test_crawl_accumulates_duplicates_from_first_page(monkeypatch: pytest.MonkeyPatch) -> None:
    rows, _ = _crawl(
        monkeypatch,
        {
            0: ([_row("a"), _row("a")], 3),
            2: ([_row("b")], 3),
        },
    )
    assert [row["persistent_id"] for row in rows] == ["a", "b"]
    assert "1 duplicate document(s)" in _log_text()
    assert "missing (the index" not in _log_text()
    assert "TRUNCATED" not in _log_text()
    assert "0 new" not in _log_text()


def test_crawl_updates_plan_when_total_shrinks(monkeypatch: pytest.MonkeyPatch) -> None:
    rows, progress = _crawl(
        monkeypatch,
        {
            0: ([_row("a"), _row("b")], 10),
            2: ([_row("c"), _row("d")], 4),
        },
    )
    assert len(rows) == 4
    assert progress == [(1, 5, 2), (2, 2, 4)]
    assert "missing (the index" not in _log_text()
    assert "TRUNCATED" not in _log_text()


def test_crawl_exactly_max_pages_is_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    rows, _ = _crawl(
        monkeypatch,
        {
            0: ([_row("a"), _row("b")], 4),
            2: ([_row("c"), _row("d")], 4),
        },
        max_pages=2,
    )
    assert len(rows) == 4
    assert "TRUNCATED" not in _log_text()


def test_crawl_cap_only_truncates_when_another_page_is_needed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows, _ = _crawl(
        monkeypatch,
        {
            0: ([_row("a"), _row("b")], 6),
            2: ([_row("c"), _row("d")], 6),
        },
        max_pages=2,
    )
    assert len(rows) == 4
    assert "TRUNCATED" in _log_text()


def test_crawl_clamped_short_first_page_keeps_paging_to_total(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Server clamps per_page (3 requested, 2 returned) but total says 5.

    The short first page must not end the crawl: paging advances by the
    actual batch length until documents_received reaches total_count.
    """
    rows, _ = _crawl(
        monkeypatch,
        {
            0: ([_row("a"), _row("b")], 5),
            2: ([_row("c"), _row("d")], 5),
            4: ([_row("e")], 5),
        },
        per_page=3,
    )
    assert [row["persistent_id"] for row in rows] == ["a", "b", "c", "d", "e"]
    assert "TRUNCATED" not in _log_text()


def test_crawl_draft_shadow_is_not_counted_as_new(monkeypatch: pytest.MonkeyPatch) -> None:
    rows, _ = _crawl(
        monkeypatch,
        {
            0: ([_row("a"), _row("a", draft=True)], 3),
            2: ([_row("b")], 3),
        },
    )
    assert len(rows) == 2
    assert rows[0]["has_draft"] is True
    assert "1 new, 1 draft shadow(s), cumulative 1" in _log_text()
    assert "missing (the index" not in _log_text()


def test_allowed_label_cache_is_token_scoped(tmp_path: Path) -> None:
    base = "https://demo.test"
    set_cached_allowed_labels(base, "collection", ["A"], "token-a")
    set_cached_allowed_labels(base, "collection", ["B"], "token-b")
    assert get_cached_allowed_labels(base, "collection", "token-a") == ["A"]
    assert get_cached_allowed_labels(base, "collection", "token-b") == ["B"]

    write_allowed_labels_cache(tmp_path, base, "collection", ["A"], "token-a")
    write_allowed_labels_cache(tmp_path, base, "collection", ["B"], "token-b")
    assert read_allowed_labels_cache(tmp_path, base, "collection", "token-a") == ["A"]
    assert read_allowed_labels_cache(tmp_path, base, "collection", "token-b") == ["B"]
    raw = (tmp_path / "curation_labels.json").read_text(encoding="utf-8")
    assert "token-a" not in raw
    assert "token-b" not in raw


def test_failed_allowed_label_probe_leaves_previous_disk_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.client import caches

    base = "https://demo.test"
    write_allowed_labels_cache(tmp_path, base, "collection", ["Previous"], "token")
    before = (tmp_path / "curation_labels.json").read_text(encoding="utf-8")
    monkeypatch.setattr(caches, "_ALLOWED_LABELS_CACHE", {})
    response = _response(
        401,
        "User with token abc is invalid.",
        "https://demo.test/api/datasets/42/allowedCurationLabels",
    )
    client = _client_with(response)
    assert client.fetch_allowed_labels_shared("collection", ["42"]) == []
    assert client.last_allowed_probe_answered() is False
    assert get_cached_allowed_labels(base, "collection", "token") is None
    assert (tmp_path / "curation_labels.json").read_text(encoding="utf-8") == before
    assert read_allowed_labels_cache(tmp_path, base, "collection", "token") == ["Previous"]


def test_failed_metadata_probe_leaves_previous_disk_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.client import caches

    base = "https://demo.test"
    fields = [{"block": "citation", "field": "title", "label": "Title"}]
    write_metadata_fields_cache(tmp_path, base, fields)
    before = (tmp_path / "metadatablocks_cache.json").read_text(encoding="utf-8")
    monkeypatch.setattr(caches, "_METADATABLOCKS_MEMO", {})
    response = _response(
        403,
        "User with token abc is invalid.",
        "https://demo.test/api/metadatablocks",
    )
    client = _client_with(response)
    with pytest.raises(requests.HTTPError) as caught:
        client.fetch_metadata_field_catalog()
    assert caught.value.response is not None
    assert caught.value.response.status_code == 403
    assert (tmp_path / "metadatablocks_cache.json").read_text(encoding="utf-8") == before
    assert read_metadata_fields_cache(tmp_path, base) == fields


@pytest.mark.parametrize("filename", ["curation_labels.json", "metadatablocks_cache.json"])
def test_truncated_cache_file_is_ignored(tmp_path: Path, filename: str) -> None:
    (tmp_path / filename).write_text('{"truncated":', encoding="utf-8")
    if filename == "curation_labels.json":
        assert read_allowed_labels_cache(tmp_path, "https://demo.test", "c", "token") is None
    else:
        assert read_metadata_fields_cache(tmp_path, "https://demo.test") is None


def test_stale_cache_slots_are_invalidated(tmp_path: Path) -> None:
    from curation.client import caches

    label_key = caches._allowed_labels_disk_key("https://demo.test", "c", "token")
    (tmp_path / "curation_labels.json").write_text(
        json.dumps(
            {
                label_key: {
                    "labels": ["old"],
                    "probed": True,
                    "v": 2,
                    "fetched_at": time.time() - caches._ALLOWED_LABELS_TTL_S - 1,
                }
            }
        ),
        encoding="utf-8",
    )
    assert read_allowed_labels_cache(tmp_path, "https://demo.test", "c", "token") is None

    metadata_key = caches._metadatablocks_disk_key("https://demo.test")
    (tmp_path / "metadatablocks_cache.json").write_text(
        json.dumps({metadata_key: {"fields": [], "fetched_at": 0}}),
        encoding="utf-8",
    )
    assert read_metadata_fields_cache(tmp_path, "https://demo.test") is None


def test_module_memos_are_bounded() -> None:
    from curation.client import caches

    old_labels = caches._ALLOWED_LABELS_CACHE
    old_metadata = caches._METADATABLOCKS_MEMO
    try:
        caches._ALLOWED_LABELS_CACHE = {}
        caches._METADATABLOCKS_MEMO = {}
        for index in range(caches._ALLOWED_LABELS_MEMO_LIMIT + 2):
            set_cached_allowed_labels("https://demo.test", f"c{index}", ["x"], "token")
        assert len(caches._ALLOWED_LABELS_CACHE) == caches._ALLOWED_LABELS_MEMO_LIMIT
        for index in range(caches._METADATA_FIELDS_MEMO_LIMIT + 2):
            caches.set_cached_metadata_fields(f"https://demo{index}.test", [])
        assert len(caches._METADATABLOCKS_MEMO) == caches._METADATA_FIELDS_MEMO_LIMIT
    finally:
        caches._ALLOWED_LABELS_CACHE = old_labels
        caches._METADATABLOCKS_MEMO = old_metadata


@pytest.mark.parametrize("status", [401, 403])
def test_lock_auth_failure_is_not_false(status: int) -> None:
    response = _response(
        status,
        "User with token abc is invalid.",
        "https://demo.test/api/datasets/42/locks",
    )
    client = _client_with(response)
    with pytest.raises(requests.HTTPError) as caught:
        client.dataset_in_review("42")
    assert caught.value.response is response
    assert caught.value.refusal_code == "authentication_failed"  # type: ignore[attr-defined]
    assert "API token" in str(caught.value)


@pytest.mark.parametrize("status", [500, 502, 503])
def test_lock_server_error_propagates(status: int, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("curation.client.client.time.sleep", lambda _s: None)
    response = _response(
        status,
        "database exploded",
        "https://demo.test/api/datasets/42/locks",
    )
    client = _client_with(response)
    with pytest.raises(requests.HTTPError) as caught:
        client.dataset_in_review("42")
    assert caught.value.response is response
    assert caught.value.response.status_code == status


def test_lock_transport_failure_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("curation.client.client.time.sleep", lambda _s: None)

    class _BoomSession:
        def get(self, url: str, **kwargs: object) -> requests.Response:
            raise requests.ConnectionError("connection refused")

        def close(self) -> None:
            pass

    client = DataverseClient("https://demo.test", "token")
    client._session = _BoomSession()  # type: ignore[assignment]
    with pytest.raises(requests.ConnectionError):
        client.dataset_in_review("42")


@pytest.mark.parametrize("status", [401, 403])
def test_original_download_preserves_auth_http_error(tmp_path: Path, status: int) -> None:
    response = _response(
        status,
        "User with token abc is invalid.",
        "https://demo.test/api/access/datafile/7",
    )
    client = _client_with(response)
    with pytest.raises(requests.HTTPError) as caught:
        client.download_datafile_original("7", tmp_path / "original.sav")
    assert caught.value.response is response
    assert caught.value.response.status_code == status
    assert "original format unavailable" not in str(caught.value)
    assert "API token" in str(caught.value)


@pytest.mark.parametrize("status", [401, 403])
def test_label_write_auth_failure_is_visible(status: int) -> None:
    response = _response(
        status,
        "User with token abc is invalid.",
        "https://demo.test/api/datasets/42/curationStatus",
    )
    client = _client_with(response)
    with pytest.raises(requests.HTTPError) as caught:
        client.set_curation_label("42", "Approved")
    assert caught.value.response is response
    assert caught.value.refusal_code == "authentication_failed"  # type: ignore[attr-defined]
    assert "Settings" in str(caught.value)


@pytest.mark.parametrize("status", [401, 403])
def test_metadata_block_auth_failure_is_not_empty_catalog(status: int) -> None:
    response = _response(
        status,
        "User with token abc is invalid.",
        "https://demo.test/api/metadatablocks",
    )
    client = _client_with(response)
    client._base_url = f"https://metadata-{status}.test"
    with pytest.raises(requests.HTTPError) as caught:
        client.fetch_metadata_field_catalog()
    assert caught.value.response is response
    assert caught.value.response.status_code == status


def test_per_file_auth_failure_preserves_original_exception(tmp_path: Path) -> None:
    response = _response(
        403,
        "User @curator is not permitted to download this restricted file.",
        "https://demo.test/api/access/datafile/7",
    )
    original = requests.HTTPError("403 forbidden", response=response)

    class _Client:
        def download_datafile_original(self, *args: Any, **kwargs: Any) -> None:
            raise original

    manager = DownloadManager(_Client(), tmp_path)
    inventory = [{"id": "7", "path": "a.tab", "tabular": True, "original_name": "a.sav"}]
    with pytest.raises(requests.HTTPError) as caught:
        manager.download_originals("pid", inventory=inventory)
    assert caught.value is original
    assert manager.original_failures[0]["error"] is original
    assert manager.original_failures[0]["status"] == 403


def test_refusal_fixtures_have_stable_reason_and_action() -> None:
    fixture_path = Path(__file__).parent / "fixtures" / "refusals.json"
    fixtures = json.loads(fixture_path.read_text(encoding="utf-8"))
    for fixture in fixtures:
        info = classify_refusal(fixture["path"], fixture["status"], fixture["body"])
        assert info.code == fixture["code"], fixture["name"]
        assert fixture["reason"].lower() in info.reason.lower(), fixture["name"]
        assert fixture["action"].lower() in info.action.lower(), fixture["name"]
        assert info.expected is fixture["expected"], fixture["name"]
        assert "stack trace" not in info.reason
        assert "internal.example" not in info.action


def test_download_path_surfaces_guestbook_action(tmp_path: Path) -> None:
    response = _response(
        400,
        "You may not download this file without the required Guestbook response.",
        "https://demo.test/api/access/dataset/42",
    )
    client = _client_with(response)
    with pytest.raises(GuestbookRequired) as caught:
        client.download_dataset_zip("42", tmp_path / "bundle.zip")
    assert "guestbook fields" in str(caught.value)
    assert "guestbook_required" in str(caught.value)


def test_download_path_does_not_hide_terms_behind_version_fallback(tmp_path: Path) -> None:
    response = _response(
        400,
        "You must accept the Terms of Access before download.",
        "https://demo.test/api/access/dataset/42",
    )
    client = _client_with(response)
    with pytest.raises(requests.HTTPError) as caught:
        client.download_dataset_zip("42", tmp_path / "bundle.zip")
    assert caught.value.response is response
    assert caught.value.refusal_code == "terms_required"  # type: ignore[attr-defined]
    assert "accept its terms" in str(caught.value)
    session = client._session
    assert len(session.get_calls) == 1  # type: ignore[attr-defined]
