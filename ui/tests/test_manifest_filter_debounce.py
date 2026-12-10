"""The file-manifest filter is debounced at 200 ms (dv-zazk).

The deferred tree rebuild is the expensive half of filtering, so five
keystrokes must build the tree once, not five times. The contract:

* a user edit arms one single-shot timer; the rebuild runs once, after it;
* a programmatic set (a restore, a clear on rebuild) does not rebuild;
* hiding the page cancels a pending rebuild, showing it catches the edit up;
* once it runs, the result is the immediate path's result.
"""

from pathlib import Path
from typing import Any

from PySide6.QtTest import QTest

from ui.widgets import SEARCH_DEBOUNCE_MS

PID = "doi:10.5072/FK2/FLTDEB"

INVENTORY = [
    {"path": "alpha.csv", "size_bytes": 10, "mimeType": "text/csv"},
    {"path": "beta.csv", "size_bytes": 20, "mimeType": "text/csv"},
]

#: The debounce plus slack for a loaded machine.
WAIT = SEARCH_DEBOUNCE_MS + 120


def _build_view(qapp: Any, tmp_path: Path, monkeypatch: Any):
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = ""
    cfg.app.workspace = tmp_path

    view = DatasetDetailView(
        cfg,
        PID,
        "Filter debounce",
        cached_metadata={"id": 1},
        cached_inventory=INVENTORY,
    )
    # The tree has to exist before a filter can rebuild it.
    view._ensure_file_tree_built()
    return view


def _rebuilds(view: Any, monkeypatch: Any) -> list[int]:
    """Count tree rebuilds without changing what a rebuild does."""
    calls: list[int] = []
    real = view._rebuild_file_tree

    def spy(rows: Any) -> None:
        calls.append(len(rows))
        real(rows)

    monkeypatch.setattr(view, "_rebuild_file_tree", spy)
    return calls


def _tree_texts(view: Any) -> list[str]:
    model = view._file_tree.model()
    if model is None:
        return []
    out: list[str] = []
    for r in range(model.rowCount()):
        item = model.item(r, 0)
        if item is not None:
            out.append(str(item.text()))
    return out


def _wait_for_debounce(qapp: Any, wait_ms: int = WAIT) -> None:
    """Wait the debounce budget, then dispatch a timer due on its final turn.

    ``QTest.qWait`` can end with a sleep and return without dispatching events
    again. On a loaded runner that leaves the debounce timer due but unserviced.
    One final event pass delivers it without extending the existing wait.
    """
    QTest.qWait(wait_ms)
    qapp.processEvents()


def test_five_keystrokes_cause_one_rebuild(qapp, tmp_path, monkeypatch):
    view = _build_view(qapp, tmp_path, monkeypatch)
    calls = _rebuilds(view, monkeypatch)
    try:
        QTest.keyClicks(view._file_filter, "alpha")
        assert not calls  # still debouncing
        _wait_for_debounce(qapp)
        assert len(calls) == 1
        assert calls[0] == 1  # one row survives the filter
        texts = _tree_texts(view)
        assert any("alpha.csv" in t for t in texts)
        assert not any("beta.csv" in t for t in texts)
    finally:
        view.deleteLater()


def test_hide_cancels_the_pending_rebuild(qapp, tmp_path, monkeypatch):
    view = _build_view(qapp, tmp_path, monkeypatch)
    calls = _rebuilds(view, monkeypatch)
    try:
        view.show()
        QTest.qWait(50)
        QTest.keyClicks(view._file_filter, "a")
        assert not calls
        view.hide()
        _wait_for_debounce(qapp)
        assert not calls  # the page is gone; nothing rebuilds
        # Showing again catches the edit up, so text and tree agree.
        view.show()
        _wait_for_debounce(qapp, 100)
        assert len(calls) == 1
    finally:
        view.deleteLater()


def test_results_match_the_immediate_path(qapp, tmp_path, monkeypatch):
    view = _build_view(qapp, tmp_path, monkeypatch)
    try:
        QTest.keyClicks(view._file_filter, "beta")
        _wait_for_debounce(qapp)
        debounced = _tree_texts(view)
        footer = view._file_footer_left.text()
        # The same text through the immediate path rebuilds the same tree.
        view._file_filter.setText("")
        view._apply_file_filter_internal()
        view._file_filter.setText("beta")
        view._apply_file_filter_internal()
        assert _tree_texts(view) == debounced
        assert view._file_footer_left.text() == footer
    finally:
        view.deleteLater()


def test_programmatic_set_does_not_rebuild(qapp, tmp_path, monkeypatch):
    view = _build_view(qapp, tmp_path, monkeypatch)
    calls = _rebuilds(view, monkeypatch)
    try:
        view._file_filter.setText("alpha")
        _wait_for_debounce(qapp)
        assert not calls
    finally:
        view.deleteLater()


def test_the_clear_affordance_rebuilds(qapp, tmp_path, monkeypatch):
    """Clearing is a user edit even though Qt reports it as textChanged."""
    view = _build_view(qapp, tmp_path, monkeypatch)
    calls = _rebuilds(view, monkeypatch)
    try:
        QTest.keyClicks(view._file_filter, "alpha")
        _wait_for_debounce(qapp)
        assert len(calls) == 1
        view._file_filter.clear()
        _wait_for_debounce(qapp)
        assert len(calls) == 2
        assert len(_tree_texts(view)) == len(INVENTORY)
    finally:
        view.deleteLater()
