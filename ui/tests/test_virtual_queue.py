"""Virtual queue table prototype: model, sort, selection, a11y (dv-udoj).

The prototype is off by default; these tests pin the behaviours it must keep
if it ever replaces the capped QTableWidget: a flat model, sorting, row
selection, a custom context menu and an accessible name.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt

from ui.queue_table import QueueTableModel, VirtualQueueTable

_COLUMNS = [("title", "Dataset Title", True), ("state", "Status", True)]
_ROWS = [
    {"title": "Beta", "state": "DRAFT"},
    {"title": "Alpha", "state": "RELEASED"},
]


def _view() -> VirtualQueueTable:
    return VirtualQueueTable(
        _COLUMNS,
        widths={0: 220, 1: 120},
        text_fn=lambda ds, key: str(ds.get(key, "")),
        sort_fn=lambda ds, key: str(ds.get(key, "")),
        tip_fn=lambda ds, key: str(ds.get(key, "")),
    )


def test_model_shape_and_content(qapp):
    model = QueueTableModel(
        _COLUMNS,
        _ROWS,
        text_fn=lambda ds, key: str(ds.get(key, "")),
        sort_fn=lambda ds, key: str(ds.get(key, "")),
    )
    assert model.rowCount() == 2
    assert model.columnCount() == 2
    from PySide6.QtCore import QModelIndex

    idx = model.index(0, 0, QModelIndex())
    assert model.data(idx, Qt.ItemDataRole.DisplayRole) == "Beta"
    assert model.headerData(0, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole) == (
        "Dataset Title"
    )


def test_sort_reorders_the_whole_set(qapp):
    view = _view()
    view.set_rows(_ROWS)
    model = view.model()
    assert isinstance(model, QueueTableModel)
    view.sortItems(0, Qt.SortOrder.AscendingOrder)
    first = model.row_at(0)
    second = model.row_at(1)
    assert first is not None
    assert second is not None
    assert first["title"] == "Alpha"
    assert second["title"] == "Beta"


def test_selection_context_menu_and_accessibility(qapp):
    view = _view()
    view.set_rows(_ROWS)
    view.show()
    qapp.processEvents()
    view.selectRow(0)
    assert view.selectionModel().hasSelection()
    assert view.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu
    assert view.accessibleName(), "the view needs an accessible name"


def test_dashboard_flag_builds_the_prototype(win, monkeypatch):
    from ui import queue_table

    dash = win._dashboard
    monkeypatch.setattr(dash, "USE_VIRTUAL_QUEUE", True, raising=False)
    table: Any = dash._build_queue_table()
    assert isinstance(table, queue_table.VirtualQueueTable)
