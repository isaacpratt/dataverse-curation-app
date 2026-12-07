"""dv-8ih1: dashboard operation-path failures reach the app log."""

from __future__ import annotations

from typing import Any

import pytest

import curation.applog as applog
from ui.dashboard import _local_downloaded_batch


@pytest.fixture(autouse=True)
def _clear_log() -> Any:
    applog.clear()
    yield
    applog.clear()


def _log_text() -> str:
    return "\n".join(applog.lines())


def test_corrupt_state_db_warns_and_falls_back(tmp_path: Any) -> None:
    (tmp_path / "state.db").write_bytes(b"this is not a sqlite database")
    stamps = _local_downloaded_batch(tmp_path, ["doi:10.5072/FK2/A"])
    assert stamps == {"doi:10.5072/FK2/A": ""}
    assert "local download timestamps unavailable (DatabaseError)" in _log_text()


def test_refresh_local_columns_failure_warns(win: Any, monkeypatch: Any) -> None:
    dash = win._dashboard
    monkeypatch.setattr(dash, "_all_datasets", [])

    def _boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("disk gone")

    monkeypatch.setattr("ui.dashboard._local_downloaded_batch", _boom)
    dash.refresh_local_columns()
    assert "local columns refresh failed (RuntimeError)" in _log_text()
