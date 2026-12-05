"""Read a queue cell from either table implementation (dv-udoj).

The dashboard queue is a virtual ``QTableView`` by default and a capped
``QTableWidget`` only as an explicit fallback. Tests that assert on cell
text, tooltip or ink must work against both, so they read through these
helpers instead of ``QTableWidgetItem`` directly.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QBrush


class _Cell:
    """The read-only surface the tests need from a cell."""

    def __init__(self, text: str, tip: str, foreground: QBrush | None) -> None:
        self._text = text
        self._tip = tip
        self._foreground = foreground

    def text(self) -> str:
        return self._text

    def toolTip(self) -> str:
        return self._tip

    def foreground(self) -> QBrush | None:
        return self._foreground


def _model(dash: Any) -> Any:
    """Return the virtual model, or None for the capped QTableWidget fallback."""
    table = dash._table
    if hasattr(table, "set_rows"):
        return table.model()
    return None


def row_count(dash: Any) -> int:
    """Return the number of painted rows, model or table."""
    model = _model(dash)
    if model is not None:
        return int(model.rowCount())
    return int(dash._table.rowCount())


def cell(dash: Any, row: int, col: int) -> _Cell:
    """Return one cell's text, tooltip and foreground brush."""
    model = _model(dash)
    if model is not None:
        idx = model.index(row, col, QModelIndex())
        text = model.data(idx, Qt.ItemDataRole.DisplayRole)
        tip = model.data(idx, Qt.ItemDataRole.ToolTipRole)
        fg = model.data(idx, Qt.ItemDataRole.ForegroundRole)
        return _Cell(str(text or ""), str(tip or ""), fg if isinstance(fg, QBrush) else QBrush())
    item = dash._table.item(row, col)
    if item is None:
        return _Cell("", "", None)
    return _Cell(item.text(), item.toolTip(), item.foreground())
