"""Release-notes core: parse, cache, and offline fallback (dv-s5d2).

The About changelog must never raise and must not spend the GitHub API's
60-requests-per-hour budget each time Settings opens. These tests inject
the fetcher and a workspace, so no test touches the network.
"""

from pathlib import Path

from ui.release_notes import (
    CACHE_NAME,
    Release,
    api_url,
    cache_path,
    load_releases,
    parse_releases,
    read_cache,
)


def _release(version: str = "v1.0.0") -> Release:
    return Release(
        version=version,
        title=version,
        published="2026-11-30",
        body="Notes for " + version,
        url="https://example.test/releases",
    )


def test_api_url_points_at_this_repository():
    url = api_url()
    assert url.startswith("https://api.github.com/repos/")
    assert url.endswith("/releases")


def test_parse_skips_drafts_keeps_prereleases_and_malformed_entries():
    payload = [
        {"tag_name": "v2.0.0", "name": "Two", "published_at": "2026-11-30T10:00:00Z"},
        {"tag_name": "v1.9.0", "draft": True},
        {"tag_name": "v1.8.0", "prerelease": True},
        {"tag_name": ""},
        "not a release",
    ]
    releases = parse_releases(payload)
    assert [r.version for r in releases] == ["v2.0.0", "v1.8.0"]
    assert releases[0].published == "2026-11-30"


def test_parse_keeps_four_releases_when_drafts_pad_the_raw_feed():
    # More than MAX_RELEASES raw entries, with drafts interleaved: the
    # display cap still yields four published releases.
    payload = [{"tag_name": "v0.9.0", "draft": True}]
    payload += [{"tag_name": f"v1.{i}.0", "prerelease": True} for i in range(6)]
    payload += [{"tag_name": "v0.1.0", "draft": True}]
    releases = parse_releases(payload)
    assert [r.version for r in releases] == ["v1.0.0", "v1.1.0", "v1.2.0", "v1.3.0"]


def test_fetch_requests_more_than_the_display_cap(monkeypatch):
    import requests

    from ui.release_notes import fetch_releases

    seen: dict[str, object] = {}

    class _Response:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return []

    def fake_get(url, *, params, headers, timeout):
        seen["params"] = params
        return _Response()

    monkeypatch.setattr(requests, "get", fake_get)
    assert fetch_releases() == []
    assert seen["params"] == {"per_page": 10}


def test_parse_keeps_at_most_the_display_limit():
    payload = [{"tag_name": f"v1.{i}.0"} for i in range(12)]
    assert len(parse_releases(payload)) == 4


def test_fetch_is_cached_for_a_day(tmp_path: Path):
    calls: list[int] = []

    def fetcher() -> list[Release]:
        calls.append(1)
        return [_release()]

    first = load_releases(workspace=tmp_path, now_s=1000, fetcher=fetcher)
    assert first["status"] == "fresh"
    assert first["releases"][0]["version"] == "v1.0.0"
    assert (tmp_path / CACHE_NAME).is_file()

    second = load_releases(workspace=tmp_path, now_s=1000 + 60, fetcher=fetcher)
    assert second["status"] == "cached"
    assert second["fetched_at"] == 1000
    assert len(calls) == 1

    forced = load_releases(force=True, workspace=tmp_path, now_s=1000 + 120, fetcher=fetcher)
    assert forced["status"] == "fresh"
    assert len(calls) == 2


def test_failed_fetch_falls_back_to_the_last_good_copy(tmp_path: Path):
    load_releases(workspace=tmp_path, now_s=1000, fetcher=lambda: [_release("v1.0.0")])

    def offline() -> list[Release]:
        raise OSError("no network")

    outcome = load_releases(force=True, workspace=tmp_path, now_s=2000, fetcher=offline)
    assert outcome["status"] == "stale"
    assert outcome["releases"][0]["version"] == "v1.0.0"
    assert outcome["fetched_at"] == 1000


def test_failed_fetch_without_a_cache_is_unavailable(tmp_path: Path):
    def offline() -> list[Release]:
        raise OSError("no network")

    outcome = load_releases(workspace=tmp_path, fetcher=offline)
    assert outcome == {"status": "unavailable", "releases": [], "fetched_at": None}


def test_corrupt_cache_is_ignored(tmp_path: Path):
    (tmp_path / CACHE_NAME).write_text("not json", encoding="utf-8")
    assert read_cache(tmp_path) == ([], None)
    assert cache_path(tmp_path) == tmp_path / CACHE_NAME
