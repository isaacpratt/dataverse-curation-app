"""Virtual queue table prototype (dv-udoj).

The dashboard queue is a ``QTableWidget``: one heap item per cell, so a
25k-row collection is 300k items and painting is capped at 2,000 rows. This
module prototypes the alternative — a ``QAbstractTableModel`` behind a
``QTableView`` — which paints only the visible rows and therefore has no cap.

It is deliberately self-contained and off by default
(``DashboardView.USE_VIRTUAL_QUEUE`` / ``DOCENT_VIRTUAL_QUEUE=1``). The
prototype keeps the behaviours a curator relies on: row selection, sorting,
a custom context menu, keyboard opening and an accessible name. The cap stays
until a benchmark shows the prototype wins (see
``tools/perf/bench_virtual_queue.py``).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import (
    QAbstractTableModel,
    QEvent,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    Qt,
    Signal,
)
from PySide6.QtGui import QKeyEvent, QKeySequence
from PySide6.QtWidgets import QApplication, QFrame, QHeaderView, QTableView, QWidget

from ui.widgets import SelectionDelegate, SortArrowHeaderView

__all__ = ["QueueTableModel", "VirtualQueueTable"]

# A shared invalid index for the model's default arguments (B008: no calls in
# argument defaults). QModelIndex() is an empty value type, safe to reuse.
_NO_INDEX = QModelIndex()


class QueueTableModel(QAbstractTableModel):
    """A flat table model over a list of queue-row dicts.

    ``columns`` is the dashboard's ``(key, header, value)`` shape; only the
    key and header are used. ``text_fn`` / ``sort_fn`` / ``tip_fn`` /
    ``fg_fn`` map a row and key to the painted text, the sort key, the
    tooltip and the foreground brush, so the view layer keeps ownership of
    formatting (the model stays Qt-only glue).
    """

    def __init__(
        self,
        columns: list[tuple[str, str, Any]],
        rows: list[dict[str, Any]] | None = None,
        *,
        text_fn: Any = None,
        sort_fn: Any = None,
        tip_fn: Any = None,
        fg_fn: Any = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._columns = list(columns)
        self._rows: list[dict[str, Any]] = list(rows or [])
        self._text_fn = text_fn
        self._sort_fn = sort_fn
        self._tip_fn = tip_fn
        self._fg_fn = fg_fn

    # -- shape ------------------------------------------------------------
    def rowCount(self, parent: QModelIndex | QPersistentModelIndex = _NO_INDEX) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex | QPersistentModelIndex = _NO_INDEX) -> int:
        return 0 if parent.isValid() else len(self._columns)

    def _key(self, column: int) -> str:
        return str(self._columns[column][0])

    def _header(self, column: int) -> str:
        return str(self._columns[column][1])

    # -- content ----------------------------------------------------------
    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> Any:
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        key = self._key(index.column())
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return self._text(row, key) if self._text_fn else row.get(key, "")
        if role == Qt.ItemDataRole.ToolTipRole:
            if self._tip_fn is not None:
                return self._tip_fn(row, key)
            return self._text(row, key) if self._text_fn else row.get(key, "")
        if role == Qt.ItemDataRole.UserRole:
            return self._sort(row, key) if self._sort_fn else row.get(key, "")
        if role == Qt.ItemDataRole.ForegroundRole:
            return self._fg_fn(row, key) if self._fg_fn is not None else None
        return None

    def headerData(
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self._header(section)
        return None

    def _text(self, row: dict[str, Any], key: str) -> str:
        return str(self._text_fn(row, key)) if self._text_fn else str(row.get(key, ""))

    def _sort(self, row: dict[str, Any], key: str) -> Any:
        return self._sort_fn(row, key) if self._sort_fn else row.get(key, "")

    # -- mutation ---------------------------------------------------------
    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        """Replace every row (a model reset; the view re-reads the slice)."""
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def sync_rows(self, rows: list[dict[str, Any]]) -> bool:
        """Adopt ``rows`` incrementally when they share our prefix (dv-wqyc).

        Progressive paints append pages (or shrink a tail): those are
        ``dataChanged`` plus insert/remove notifications, so the view
        keeps its selection and scroll instead of resetting the model.
        Any other shape (filter/sort/reorder) falls back to a reset and
        returns False. The stored rows always end up exactly ``rows``.
        """
        new_rows = list(rows)
        old_rows = self._rows
        overlap = min(len(old_rows), len(new_rows))

        def _pid(row: dict[str, Any]) -> str:
            try:
                return str(row.get("persistent_id") or "")
            except Exception:
                return ""

        for i in range(overlap):
            if _pid(old_rows[i]) != _pid(new_rows[i]):
                self.set_rows(new_rows)
                return False
        # Same prefix: refresh those rows in place, then notify the tail.
        for i in range(overlap):
            old_rows[i] = new_rows[i]
        if overlap and self._columns:
            top_left = self.index(0, 0)
            bottom_right = self.index(overlap - 1, len(self._columns) - 1)
            self.dataChanged.emit(top_left, bottom_right)
        if len(new_rows) > len(old_rows):
            self.beginInsertRows(_NO_INDEX, len(old_rows), len(new_rows) - 1)
            self._rows.extend(new_rows[len(old_rows) :])
            self.endInsertRows()
        elif len(new_rows) < len(old_rows):
            self.beginRemoveRows(_NO_INDEX, len(new_rows), len(old_rows) - 1)
            del self._rows[len(new_rows) :]
            self.endRemoveRows()
        return True

    def row_at(self, row: int) -> dict[str, Any] | None:
        """Return the source dict for a model row (selection → dataset)."""
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        """Sort the whole set in place (the view paints only the top rows)."""
        key = self._key(column)
        reverse = order == Qt.SortOrder.DescendingOrder
        self.beginResetModel()
        try:
            self._rows.sort(key=lambda r: self._sort(r, key), reverse=reverse)
        finally:
            self.endResetModel()


class VirtualQueueTable(QTableView):
    """A ``QTableView`` that paints only the visible rows of a queue model.

    Implements the surface the dashboard uses from ``AppTable``: a
    ``user_layout_changed`` signal for persisted gestures, ``sortItems``,
    content-fit helpers and a Ctrl+C copy filter. Selection, sorting, the
    context menu and keyboard opening behave like the capped table.
    """

    user_layout_changed = Signal()
    columns_fitted = Signal()

    def __init__(
        self,
        columns: list[tuple[str, str, Any]],
        *,
        widths: dict[int, int] | None = None,
        row_height: int = 40,
        text_fn: Any = None,
        sort_fn: Any = None,
        tip_fn: Any = None,
        fg_fn: Any = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._model = QueueTableModel(
            columns, text_fn=text_fn, sort_fn=sort_fn, tip_fn=tip_fn, fg_fn=fg_fn, parent=self
        )
        # True once anybody (header click, restore, dashboard) sorts: the
        # dashboard re-applies that sort after each progressive paint
        # instead of losing it to the next model reset (dv-wqyc).
        self._user_sorted = False
        self.setModel(self._model)
        # AppTable parity: the content-fit latch (dv-81l).
        self._auto_fit = True
        # The kit header draws the sort arrow itself (matches AppTable).
        self.setHorizontalHeader(SortArrowHeaderView(Qt.Orientation.Horizontal, self))
        hdr = self.horizontalHeader()
        hdr.setStretchLastSection(False)
        hdr.setSectionsMovable(True)
        hdr.setSectionsClickable(True)
        hdr.setTextElideMode(Qt.TextElideMode.ElideRight)
        hdr.setSortIndicatorShown(True)
        for i in range(len(columns)):
            self.setColumnWidth(i, (widths or {}).get(i, 120))
            hdr.setSectionResizeMode(i, QHeaderView.ResizeMode.Interactive)
        self.setShowGrid(False)
        self.setFrameStyle(QFrame.Shape.NoFrame)
        self.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(row_height)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSortingEnabled(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setItemDelegate(SelectionDelegate(self))
        # Any indicator change from here on is a real sort (header click,
        # layout restore, dashboard): remember it so paints re-apply it.
        hdr.sortIndicatorChanged.connect(self._on_sort_indicator_changed)
        from ui.i18n import t

        self.setAccessibleName(t("dashboard.queue.title"))
        hdr.sectionResized.connect(self._on_section_resized)
        hdr.sectionMoved.connect(self._on_section_moved)
        self._install_copy_filter()

    # -- AppTable surface used by the dashboard ---------------------------
    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        self._model.set_rows(rows)
        # Mirror AppTable: a new row set re-fits the columns to the viewport.
        self.columns_fitted.emit()

    def set_rows_incremental(self, rows: list[dict[str, Any]]) -> bool:
        """Progressive paint: insert/changed-notify instead of a reset."""
        incremental = self._model.sync_rows(rows)
        self.columns_fitted.emit()
        return incremental

    def sortByColumn(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self._user_sorted = True
        super().sortByColumn(column, order)

    def setRowCount(self, count: int) -> None:
        """AppTable parity: only the empty reset is used by the dashboard."""
        if count == 0:
            self._model.set_rows([])

    def sortItems(self, column: int, order: Qt.SortOrder) -> None:
        """Sort by ``column`` (AppTable parity for the benchmark)."""
        self._user_sorted = True
        self._model.sort(column, order)
        self.horizontalHeader().setSortIndicator(column, order)

    def refit_columns_to_content(self) -> None:
        self.resizeColumnsToContents()

    def fit_columns_to_content(self) -> None:
        self.resizeColumnsToContents()

    def disable_auto_fit(self) -> None:
        self._auto_fit = False

    def enable_auto_fit(self) -> None:
        self._auto_fit = True

    def _on_sort_indicator_changed(self, *_args: Any) -> None:
        self._user_sorted = True

    def _on_section_resized(self, *_args: Any) -> None:
        self.user_layout_changed.emit()

    def _on_section_moved(self, *_args: Any) -> None:
        self.user_layout_changed.emit()

    def _install_copy_filter(self) -> None:
        table = self

        class _CopyFilter(QObject):
            def eventFilter(self, _obj: QObject, event: QEvent) -> bool:
                if (
                    event.type() == QEvent.Type.KeyPress
                    and isinstance(event, QKeyEvent)
                    and event.matches(QKeySequence.StandardKey.Copy)
                ):
                    indexes = table.selectedIndexes()
                    if indexes:
                        rows: dict[int, list[str]] = {}
                        for idx in indexes:
                            rows.setdefault(idx.row(), []).append(str(idx.data() or ""))
                        lines = ["\t".join(rows[r]) for r in sorted(rows)]
                        QApplication.clipboard().setText("\n".join(lines))
                        return True
                return False

        self.installEventFilter(_CopyFilter(self))
        # Keep the filter alive as long as the view.
        self._copy_filter_ref = self.findChildren(_CopyFilter)[-1]
