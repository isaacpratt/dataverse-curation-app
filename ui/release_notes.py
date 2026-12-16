"""Changelog for the About pane: the repo's published GitHub releases.

The About pane shows what shipped, read from the same public releases the
updater installs from (``engine.feed.REPO_URL``) instead of carrying a
second copy of ``CHANGELOG.md`` that would drift. The core is Qt-free and
testable; the worker at the bottom is the thin QThread wrapper.

Offline is a normal state, not an error: the last good copy is cached per
workspace for a day (the API allows 60 requests an hour per IP), and a
failed fetch falls back to that copy. With no cache the pane shows the
releases-page pointer and nothing raises.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import requests

from engine.feed import REPO_URL

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

CACHE_NAME = "release_notes.json"
CACHE_TTL_S = 24 * 60 * 60
MAX_RELEASES = 4
_TIMEOUT_S = 8.0


@dataclass(frozen=True)
class Release:
    """One published release, flattened to the fields the pane renders."""

    version: str
    title: str
    published: str  # YYYY-MM-DD
    body: str
    url: str


def api_url() -> str:
    """Return the GitHub releases endpoint for this project, from REPO_URL."""
    slug = REPO_URL.rstrip("/").rsplit("github.com/", 1)[-1]
    return f"https://api.github.com/repos/{slug}/releases"


def parse_releases(payload: Any) -> list[Release]:
    """Turn the API payload (or a cached list) into releases, newest first.

    Drafts are skipped; prereleases are kept. The About pane is
    informational, not the installer: the updater has its own stable-channel
    policy, while this list shows what shipped, including the release
    candidates testers run. Malformed entries are dropped rather than
    raising.
    """
    out: list[Release] = []
    if not isinstance(payload, list):
        return out
    for item in payload:
        if not isinstance(item, dict):
            continue
        if item.get("draft"):
            continue
        version = str(item.get("tag_name") or "").strip()
        if not version:
            continue
        out.append(
            Release(
                version=version,
                title=str(item.get("name") or version).strip(),
                published=str(item.get("published_at") or "")[:10],
                body=str(item.get("body") or "").strip(),
                url=str(item.get("html_url") or "").strip(),
            )
        )
        if len(out) >= MAX_RELEASES:
            break
    return out


def _from_cache(payload: Any) -> list[Release]:
    """Read the workspace cache (dataclass field names, not API keys)."""
    out: list[Release] = []
    if not isinstance(payload, list):
        return out
    for item in payload:
        if not isinstance(item, dict):
            continue
        version = str(item.get("version") or "").strip()
        if not version:
            continue
        out.append(
            Release(
                version=version,
                title=str(item.get("title") or version).strip(),
                published=str(item.get("published") or ""),
                body=str(item.get("body") or ""),
                url=str(item.get("url") or ""),
            )
        )
        if len(out) >= MAX_RELEASES:
            break
    return out


def fetch_releases(timeout: float = _TIMEOUT_S) -> list[Release]:
    """One unauthenticated query of the public releases API."""
    response = requests.get(
        api_url(),
        # Fetch more than the display cap so filtering (drafts) cannot
        # starve the list as releases grow; MAX_RELEASES still caps what
        # the pane shows.
        params={"per_page": 10},
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Dataverse-Docent",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    return parse_releases(response.json())


# --------------------------------------------------------------------------
# Cache (workspace/release_notes.json)
# --------------------------------------------------------------------------


def _resolve_workspace(workspace: Path | str | None) -> Path | None:
    if workspace is not None:
        return Path(workspace)
    try:
        from curation.config import Config

        return Path(Config.load(None).app.workspace)
    except Exception:
        return None


def cache_path(workspace: Path | str | None = None) -> Path | None:
    ws = _resolve_workspace(workspace)
    return ws / CACHE_NAME if ws is not None else None


def read_cache(workspace: Path | str | None = None) -> tuple[list[Release], int | None]:
    """Return (releases, fetched_at); ([], None) when absent or unreadable."""
    path = cache_path(workspace)
    if path is None:
        return [], None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return [], None
    if not isinstance(data, dict):
        return [], None
    try:
        fetched_at = int(data["fetched_at"]) if data.get("fetched_at") is not None else None
    except (TypeError, ValueError):
        fetched_at = None
    return _from_cache(data.get("releases")), fetched_at


def write_cache(
    releases: list[Release],
    now_s: float | None = None,
    workspace: Path | str | None = None,
) -> None:
    """Write atomically so a reader never sees a half-written file."""
    path = cache_path(workspace)
    if path is None:
        return
    payload = {
        "fetched_at": int(now_s if now_s is not None else time.time()),
        "releases": [asdict(release) for release in releases],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


Fetcher = Callable[[], list[Release]]


def load_releases(
    *,
    force: bool = False,
    workspace: Path | str | None = None,
    now_s: float | None = None,
    fetcher: Fetcher | None = None,
) -> dict[str, Any]:
    """Return the changelog outcome as a plain dict; never raises.

    Outcome keys:
      status:     fresh | cached | stale | unavailable
      releases:   list of release dicts, newest first
      fetched_at: epoch seconds of the copy shown, or None
    """
    cached, fetched_at = read_cache(workspace)
    now = now_s if now_s is not None else time.time()
    if cached and not force and fetched_at is not None and now - fetched_at < CACHE_TTL_S:
        return {
            "status": "cached",
            "releases": [asdict(release) for release in cached],
            "fetched_at": fetched_at,
        }
    try:
        releases = (fetcher or fetch_releases)()
    except Exception:
        if cached:
            return {
                "status": "stale",
                "releases": [asdict(release) for release in cached],
                "fetched_at": fetched_at,
            }
        return {"status": "unavailable", "releases": [], "fetched_at": None}
    write_cache(releases, now_s=now, workspace=workspace)
    return {
        "status": "fresh",
        "releases": [asdict(release) for release in releases],
        "fetched_at": int(now),
    }


# --------------------------------------------------------------------------
# QThread wrapper (the UI side)
# --------------------------------------------------------------------------

from PySide6.QtCore import QThread, Signal  # noqa: E402


class ReleaseNotesWorker(QThread):
    """One changelog query off the GUI thread; the pane renders the dict."""

    finished = Signal(dict)

    def __init__(self, force: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from ui.workers import register_worker

        self._force = force
        register_worker(self)

    def run(self) -> None:
        outcome: dict[str, Any] = {"status": "unavailable", "releases": [], "fetched_at": None}
        try:
            outcome = load_releases(force=self._force)
        except Exception:  # pragma: no cover - load_releases never raises
            pass
        self.finished.emit(outcome)
