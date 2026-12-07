"""dv-8ih1: operation-path failures are logged, never silently swallowed.

The helpers below keep their "never raises" contract, but a failed write or
read must leave a line in the app log. Each test forces the failure and
asserts the operation name and exception type, plus (for the cache writes)
that the API token never reaches the log.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import curation.applog as applog
from curation import startup_probe
from curation.client import caches, read_allowed_labels_cache, write_allowed_labels_cache
from curation.download_manager import DownloadManager
from curation.storage import (
    clear_table_state,
    read_ui_pref,
    save_table_state,
    write_size_entry,
    write_ui_pref,
)


@pytest.fixture(autouse=True)
def _clear_log() -> Any:
    applog.clear()
    yield
    applog.clear()


def _log_text() -> str:
    return "\n".join(applog.lines())


class _Header:
    """The smallest header shape save_table_state/snapshot_table_view read."""

    def count(self) -> int:
        return 1

    def sectionSize(self, _index: int) -> int:
        return 120

    def isSectionHidden(self, _index: int) -> bool:
        return False

    def visualIndex(self, index: int) -> int:
        return index

    def isSortIndicatorShown(self) -> bool:
        return False


def _raise_oserror(*_args: object, **_kwargs: object) -> None:
    raise OSError("disk full")


# -- storage -----------------------------------------------------------------


def test_corrupt_ui_prefs_read_logs(tmp_path: Path) -> None:
    (tmp_path / "ui_prefs.json").write_text("{not json", encoding="utf-8")
    assert read_ui_pref(tmp_path, "last_page", "dashboard") == "dashboard"
    assert "ui preference read failed (JSONDecodeError)" in _log_text()


def test_ui_pref_write_failure_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("curation.storage._atomic_write_json", _raise_oserror)
    write_ui_pref(tmp_path, "last_page", "files")
    assert "ui preference write failed (OSError)" in _log_text()


def test_size_cache_write_failure_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("curation.storage._atomic_write_json", _raise_oserror)
    write_size_entry(tmp_path, "doi:10.5072/FK2/A", 10, 1)
    assert "size cache write failed (OSError)" in _log_text()


def test_table_layout_save_failure_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("curation.storage._atomic_write_json", _raise_oserror)
    save_table_state(tmp_path, "dashboard", _Header())
    assert "table layout save failed (OSError)" in _log_text()


def test_corrupt_table_layout_clear_logs(tmp_path: Path) -> None:
    (tmp_path / "table_layout.json").write_text("{not json", encoding="utf-8")
    clear_table_state(tmp_path, "dashboard")
    assert "table layout read failed (JSONDecodeError)" in _log_text()


# -- caches ------------------------------------------------------------------


def test_corrupt_labels_cache_read_logs(tmp_path: Path) -> None:
    (tmp_path / "curation_labels.json").write_text("{not json", encoding="utf-8")
    assert read_allowed_labels_cache(tmp_path, "https://demo.test", "c") is None
    assert "allowed-labels cache read failed (JSONDecodeError)" in _log_text()


def test_labels_cache_write_failure_logs_without_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "super-secret-token-value"
    monkeypatch.setattr(caches, "_write_json_atomic", _raise_oserror)
    write_allowed_labels_cache(tmp_path, "https://demo.test", "c", ["A"], secret)
    text = _log_text()
    assert "allowed-labels cache write failed (OSError)" in text
    assert secret not in text


def test_inventory_invalidation_failure_logs(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_args: object, **_kwargs: object) -> tuple[str, str]:
        raise ValueError("bad key")

    monkeypatch.setattr(caches, "_me_cache_key", _boom)
    caches.invalidate_inventory_cache("doi:10.5072/FK2/A", "https://demo.test")
    assert "inventory cache invalidation failed (ValueError)" in _log_text()


# -- download manager --------------------------------------------------------


class _UnreadableRoot:
    """A staged-files root whose first stat fails like an ejected drive."""

    def exists(self) -> bool:
        raise OSError("device unavailable")


class _BrokenDownloadManager(DownloadManager):
    def files_dir(self, persistent_id: str) -> Any:
        return _UnreadableRoot()


def test_unreadable_staged_tree_logs_and_returns_missing(tmp_path: Path) -> None:
    manager = _BrokenDownloadManager(client=None, workspace=tmp_path)
    assert manager.missing_files("doi:10.5072/FK2/A", inventory=[]) == []
    assert "staged-files scan incomplete (OSError)" in _log_text()


# -- startup probe -----------------------------------------------------------


def test_startup_probe_swallows_only_os_errors(tmp_path: Path, monkeypatch: Any) -> None:
    target = tmp_path / "startup.log"
    target.mkdir()
    monkeypatch.setenv("DOCENT_STARTUP_LOG", str(target))
    # An unwritable destination (here: a directory) must never break a launch.
    startup_probe.mark("unwritable")


def test_startup_probe_lets_programming_errors_surface(monkeypatch: Any) -> None:
    monkeypatch.setenv("DOCENT_STARTUP_LOG", "ignored.log")
    monkeypatch.setattr(startup_probe, "_process_start_epoch", _raising_runtime)
    with pytest.raises(RuntimeError):
        startup_probe.mark("bug")


def _raising_runtime() -> float | None:
    raise RuntimeError("boom")
