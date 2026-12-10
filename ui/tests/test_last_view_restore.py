"""Launch restore: reopen the last dataset, page and section (dv-y9ev).

A restart harness in pytest-qt: one window per case, each with its own
workspace, so a record written by one case cannot leak into another. The
network is never touched - the detail view's first load is stubbed and the
crawl is skipped by running without a token.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

BASE = "https://example.invalid"
PID = "doi:10.5072/FK2/LAST"


@pytest.fixture(autouse=True)
def _no_detail_fetch(monkeypatch):
    """Keep the detail view's deferred metadata load off the network."""
    from ui.dataset import DatasetDetailView

    monkeypatch.setattr(DatasetDetailView, "_on_load_metadata", lambda self: None)


def _cfg(workspace: Path, base_url: str = BASE, token: str = ""):
    from curation.config import Config

    cfg = Config()
    cfg.dataverse.base_url = base_url
    cfg.dataverse.collection = "demo"
    cfg.dataverse.api_token = token
    cfg.app.workspace = workspace
    return cfg


def _window(qapp, workspace: Path, base_url: str = BASE, token: str = ""):
    from ui.main_window import MainWindow

    window = MainWindow(_cfg(workspace, base_url, token))
    window.show()
    for _ in range(6):
        qapp.processEvents()
    return window


def _seed_queue(window, pids: list[str]) -> None:
    """Put rows in the dashboard the way a finished crawl would."""
    dash = window._dashboard
    dash._all_datasets = [
        {"persistent_id": pid, "title": f"Title {index}", "state": "DRAFT"}
        for index, pid in enumerate(pids)
    ]
    dash._crawled = True
    dash._apply_filter()


def _write_record(workspace: Path, **over: Any) -> None:
    from curation.storage import write_last_view

    values: dict[str, Any] = {
        "base_url": BASE,
        "api_token": "",
        "persistent_id": PID,
        "page": "response",
        "section": "file_checks",
        "title": "Title 0",
    }
    values.update(over)
    write_last_view(
        workspace,
        str(values["base_url"]),
        str(values["api_token"]),
        str(values["persistent_id"]),
        str(values["page"]),
        str(values["section"]),
        str(values["title"]),
    )


def test_restart_reopens_the_same_dataset_page_and_section(qapp, tmp_path):
    from curation.storage import read_last_view

    _write_record(tmp_path)
    win = _window(qapp, tmp_path)
    try:
        _seed_queue(win, [PID])
        win.start_background_load()
        for _ in range(6):
            qapp.processEvents()

        assert win._detail is not None, "the dataset must reopen"
        assert win._detail._pid == PID
        assert win._detail._pages.currentIndex() == 1, "the Response page returns"
        assert win._stack.currentWidget() is win._detail
        # The record survives a restore that worked, page and all.
        record = read_last_view(tmp_path)
        assert record is not None
        assert record["page"] == "response"
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_restart_without_a_record_stays_on_the_dashboard(qapp, tmp_path):
    win = _window(qapp, tmp_path)
    try:
        _seed_queue(win, [PID])
        win.start_background_load()
        assert win._detail is None
        assert win._stack.currentWidget() is win._dashboard
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_unresolvable_pid_falls_back_with_a_quiet_note(qapp, tmp_path):
    from curation.storage import read_last_view

    _write_record(tmp_path)
    win = _window(qapp, tmp_path)
    try:
        _seed_queue(win, ["doi:10.5072/FK2/OTHER"])
        win.start_background_load()
        for _ in range(4):
            qapp.processEvents()

        assert win._detail is None, "a pid that no longer resolves must not open"
        assert win._stack.currentWidget() is win._dashboard
        assert win._dashboard._progress.text(), "the fallback says so, quietly"
        # A stale record is dropped so the next launch does not nag again.
        assert read_last_view(tmp_path) is None
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_other_instance_is_never_restored(qapp, tmp_path):
    _write_record(tmp_path, base_url="https://other.example.org")
    win = _window(qapp, tmp_path)
    try:
        _seed_queue(win, [PID])
        win.start_background_load()
        assert win._detail is None
        assert win._stack.currentWidget() is win._dashboard
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_other_token_is_never_restored(qapp, tmp_path):
    _write_record(tmp_path, api_token="token-one")
    win = _window(qapp, tmp_path, token="token-two")
    try:
        _seed_queue(win, [PID])
        win.start_background_load()
        assert win._detail is None, "another account's dataset must not open"
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_leaving_the_dataset_forgets_it(qapp, tmp_path):
    from curation.storage import read_last_view

    _write_record(tmp_path)
    win = _window(qapp, tmp_path)
    try:
        _seed_queue(win, [PID])
        win.start_background_load()
        assert win._detail is not None
        win._show_dashboard()
        assert read_last_view(tmp_path) is None, "the curator chose the queue"
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()


def test_changing_instance_drops_the_record(qapp, tmp_path):
    from curation.storage import read_last_view

    _write_record(tmp_path)
    win = _window(qapp, tmp_path)
    try:
        _seed_queue(win, [PID])
        win.start_background_load()
        assert win._detail is not None
        win._config.dataverse.base_url = "https://other.example.org"
        win._forget_last_view_on_config_change()
        assert read_last_view(tmp_path) is None
    finally:
        win.close()
        win.deleteLater()
        qapp.processEvents()
