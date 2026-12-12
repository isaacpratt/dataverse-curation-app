"""Short-lived, token-keyed file-inventory cache (dv-wwy3).

The versions, compare and download paths all need the same inventory within
a session. These tests pin the contract: a hit costs no GET, a miss/expiry/
token-or-instance change refetches, a failed fetch is never cached, the memo
is bounded, and a new version invalidates the pid.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from curation.client import DataverseClient, caches


def _client(base: str = "https://example.invalid", token: str = "token") -> DataverseClient:
    return DataverseClient(base, token)


def _version_doc(files: list[dict[str, Any]]) -> dict[str, Any]:
    return {"files": files}


def _file(name: str = "a.csv", size: int = 3) -> dict[str, Any]:
    return {"dataFile": {"filename": name, "size": size}}


def test_two_opens_inside_ttl_cause_one_get(monkeypatch: pytest.MonkeyPatch) -> None:
    caches.invalidate_inventory_cache()
    client = _client()
    calls = {"n": 0}

    def _fetch(identifier: str, version: str = "draft", **_kw: Any) -> Any:
        calls["n"] += 1
        return _version_doc([_file()]), ":draft", []

    monkeypatch.setattr(client, "_fetch_version_data", _fetch)
    try:
        first = client.get_file_inventory("doi:10.5072/FK2/A")
        second = client.get_file_inventory("doi:10.5072/FK2/A")
    finally:
        caches.invalidate_inventory_cache()
    assert calls["n"] == 1
    assert first == second
    assert first[0]["path"] == "a.csv"


def test_different_pid_or_version_misses(monkeypatch: pytest.MonkeyPatch) -> None:
    caches.invalidate_inventory_cache()
    client = _client()
    calls: list[str] = []

    def _fetch(identifier: str, version: str = "draft", **_kw: Any) -> Any:
        calls.append(f"{identifier}|{version}")
        return _version_doc([_file()]), ":draft", []

    monkeypatch.setattr(client, "_fetch_version_data", _fetch)
    try:
        client.get_file_inventory("doi:10.5072/FK2/A")
        client.get_file_inventory("doi:10.5072/FK2/A")  # hit
        client.get_file_inventory("doi:10.5072/FK2/B")  # different pid
        client.get_file_inventory("doi:10.5072/FK2/A", version="latest")  # version
    finally:
        caches.invalidate_inventory_cache()
    assert calls == [
        "doi:10.5072/FK2/A|draft",
        "doi:10.5072/FK2/B|draft",
        "doi:10.5072/FK2/A|latest",
    ]


def test_ttl_expiry_refetches(monkeypatch: pytest.MonkeyPatch) -> None:
    caches.invalidate_inventory_cache()
    client = _client()
    calls = {"n": 0}
    clock = {"t": 1000.0}
    monkeypatch.setattr(time, "monotonic", lambda: clock["t"])

    def _fetch(identifier: str, version: str = "draft", **_kw: Any) -> Any:
        calls["n"] += 1
        return _version_doc([_file()]), ":draft", []

    monkeypatch.setattr(client, "_fetch_version_data", _fetch)
    try:
        client.get_file_inventory("doi:10.5072/FK2/A")
        clock["t"] += caches._INVENTORY_TTL_S - 1
        client.get_file_inventory("doi:10.5072/FK2/A")  # still fresh
        clock["t"] += 2
        client.get_file_inventory("doi:10.5072/FK2/A")  # expired
    finally:
        caches.invalidate_inventory_cache()
    assert calls["n"] == 2


def test_token_and_instance_separation(monkeypatch: pytest.MonkeyPatch) -> None:
    caches.invalidate_inventory_cache()
    calls: list[tuple[str, str]] = []

    def _make(base: str, token: str) -> DataverseClient:
        client = _client(base, token)

        def _fetch(identifier: str, version: str = "draft", **_kw: Any) -> Any:
            calls.append((base, token))
            return _version_doc([_file()]), ":draft", []

        monkeypatch.setattr(client, "_fetch_version_data", _fetch)
        return client

    try:
        _make("https://a.test", "token-a").get_file_inventory("doi:10.5072/FK2/A")
        _make("https://a.test", "token-a").get_file_inventory("doi:10.5072/FK2/A")  # hit
        _make("https://a.test", "token-b").get_file_inventory("doi:10.5072/FK2/A")  # token
        _make("https://b.test", "token-a").get_file_inventory("doi:10.5072/FK2/A")  # instance
    finally:
        caches.invalidate_inventory_cache()
    assert calls == [
        ("https://a.test", "token-a"),
        ("https://a.test", "token-b"),
        ("https://b.test", "token-a"),
    ]


def test_failed_fetch_is_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    caches.invalidate_inventory_cache()
    client = _client()
    calls = {"n": 0}

    def _fetch(identifier: str, version: str = "draft", **_kw: Any) -> Any:
        calls["n"] += 1
        raise RuntimeError("offline")

    monkeypatch.setattr(client, "_fetch_version_data", _fetch)
    try:
        for _ in range(2):
            with pytest.raises(RuntimeError):
                client.get_file_inventory("doi:10.5072/FK2/A")
    finally:
        caches.invalidate_inventory_cache()
    assert calls["n"] == 2
    assert (
        caches.get_cached_inventory("https://example.invalid", "token", "doi:10.5072/FK2/A") is None
    )


def test_memo_is_bounded() -> None:
    caches.invalidate_inventory_cache()
    try:
        for index in range(caches._INVENTORY_MEMO_LIMIT + 5):
            caches.set_cached_inventory(
                "https://demo.test", "token", f"doi:10.5072/FK2/{index}", []
            )
        assert len(caches._INVENTORY_CACHE) == caches._INVENTORY_MEMO_LIMIT
    finally:
        caches.invalidate_inventory_cache()


def test_new_version_invalidates_the_pid() -> None:
    caches.invalidate_inventory_cache()
    base, token, pid = "https://demo.test", "token", "doi:10.5072/FK2/A"
    caches.set_cached_inventory(base, token, pid, [_file()])
    assert caches.get_cached_inventory(base, token, pid) is not None
    # A changed version signature (a new version/upload) drops the entry.
    assert caches.note_inventory_version(base, token, pid, "1.0@2026-01-01") is True
    assert caches.get_cached_inventory(base, token, pid) is None
    # The same signature again is a no-op.
    caches.set_cached_inventory(base, token, pid, [_file()])
    assert caches.note_inventory_version(base, token, pid, "1.0@2026-01-01") is False
    assert caches.get_cached_inventory(base, token, pid) is not None
    caches.invalidate_inventory_cache()


def test_fallback_inventory_is_not_cached_under_requested_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A published fallback for a draft request must warn on every call.

    Caching it under "draft" would serve the published inventory later
    with no warning. The fallback may be cached under its actual version.
    """
    import curation.applog as applog

    caches.invalidate_inventory_cache()
    client = _client()
    calls = {"n": 0}

    def _fetch(identifier: str, version: str = "draft", **_kw: Any) -> Any:
        calls["n"] += 1
        return _version_doc([_file()]), ":latest", ["=403"]

    monkeypatch.setattr(client, "_fetch_version_data", _fetch)
    applog.clear()
    try:
        first = client.get_file_inventory("doi:10.5072/FK2/A")  # draft requested
        second = client.get_file_inventory("doi:10.5072/FK2/A")  # draft again
        warned = "\n".join(applog.lines()).count("requested :draft unavailable")
        cached_draft = caches.get_cached_inventory(
            "https://example.invalid", "token", "doi:10.5072/FK2/A", "draft"
        )
        cached_actual = caches.get_cached_inventory(
            "https://example.invalid", "token", "doi:10.5072/FK2/A", "latest"
        )
    finally:
        caches.invalidate_inventory_cache()
        applog.clear()
    assert first == second
    assert calls["n"] == 2  # draft was not served from the fallback cache
    assert warned == 2  # every draft request re-issues the warning
    assert cached_draft is None
    assert cached_actual is not None


def test_inventory_cache_deep_copies_on_set_and_get() -> None:
    """Nested mutation of the source or of a returned copy must not leak."""
    caches.invalidate_inventory_cache()
    base, token, pid = "https://demo.test", "token", "doi:10.5072/FK2/A"
    source: list[dict[str, Any]] = [{"path": "a.csv", "meta": {"tags": ["x"]}}]
    try:
        caches.set_cached_inventory(base, token, pid, source)
        source[0]["meta"]["tags"].append("polluted-after-set")
        source[0]["path"] = "mutated.csv"
        got = caches.get_cached_inventory(base, token, pid)
        assert got == [{"path": "a.csv", "meta": {"tags": ["x"]}}]
        assert got is not None
        got[0]["meta"]["tags"].append("polluted-after-get")
        again = caches.get_cached_inventory(base, token, pid)
        assert again == [{"path": "a.csv", "meta": {"tags": ["x"]}}]
    finally:
        caches.invalidate_inventory_cache()


def test_invalidate_one_pid_leaves_others() -> None:
    caches.invalidate_inventory_cache()
    base, token = "https://demo.test", "token"
    caches.set_cached_inventory(base, token, "doi:10.5072/FK2/A", [_file()])
    caches.set_cached_inventory(base, token, "doi:10.5072/FK2/B", [_file()])
    caches.invalidate_inventory_cache(
        persistent_id="doi:10.5072/FK2/A", base_url=base, api_token=token
    )
    assert caches.get_cached_inventory(base, token, "doi:10.5072/FK2/A") is None
    assert caches.get_cached_inventory(base, token, "doi:10.5072/FK2/B") is not None
    caches.invalidate_inventory_cache()
