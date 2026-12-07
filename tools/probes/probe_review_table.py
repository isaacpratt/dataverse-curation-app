"""Probe: every rules-table row has one shape (dv-7zv, dv-qxpu).

Builds the real Review configuration page on a temp workspace and checks
the rules table's geometry at two window sizes: three columns in Field |
Level | Check order with no header band, both dropdown faces 32px high and
vertically centred in their 40px row (4px above, 4px below, 8px either
side), every row the same height, and no horizontal scrollbar at 1440x900
or 960x720.

dv-qxpu moved the dropdowns out of the rows: the table paints each closed
face through one shared prototype per column and builds a single editor
only while a cell is edited, so the probe opens the same editor the user
gets and measures it against the cell rect. It also counts the combos the
built page owns: two paint faces and nothing else until an edit starts.

Run: python tools/probes/probe_review_table.py
"""

from __future__ import annotations

import sys

from _common import Report, boot, save_artifact


def _pump(app, rounds: int = 10) -> None:
    for _ in range(rounds):
        app.processEvents()


def _rows(view):
    return list(view._iter_rows())


def _field_rows(view):
    return [item for item in _rows(view) if view._row_data(item).get("kind") == "field"]


def _check_editor_geometry(view, rows, app, report) -> None:
    """Every field cell opens a 32px editor inset by the same margins."""
    from PySide6.QtCore import QCoreApplication, QEvent

    from ui.review_config import _CELL_H_MARGIN, _CELL_V_MARGIN

    def _flush_deletes() -> None:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    tree = view._field_tree
    missing, bad_height, bad_gap = [], [], []
    for item in rows:
        for column in (1, 2):
            combo = view._open_cell_editor(item, column)
            if combo is None:
                missing.append((tree.indexOfTopLevelItem(item), column))
                continue
            rect = tree.visualRect(tree.indexFromItem(item, column))
            if combo.height() != 32:
                bad_height.append(combo.height())
            above = combo.geometry().top() - rect.top()
            below = rect.bottom() - combo.geometry().bottom()
            left = combo.geometry().left() - rect.left()
            right = rect.right() - combo.geometry().right()
            if (above, below) != (_CELL_V_MARGIN, _CELL_V_MARGIN):
                bad_gap.append(("vertical", above, below))
            if (left, right) != (_CELL_H_MARGIN, _CELL_H_MARGIN):
                bad_gap.append(("horizontal", left, right))
            view._close_cell_editor()
            _flush_deletes()
    report.check(not missing, "every field row can open both editors", f"missing={missing[:4]}")
    report.check(not bad_height, "every editor is 32px high", f"heights={sorted(set(bad_height))}")
    report.check(
        not bad_gap,
        "every editor sits 4px above/below and 8px either side of its cell",
        f"gaps={sorted(set(bad_gap))[:4]}",
    )


def main() -> int:
    app, cfg = boot()
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QComboBox

    def _flush_deletes() -> None:
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    view = None
    report = Report("review rules table")
    try:
        from curation.config import Config  # noqa: F401 - imported by boot already
        from ui.review_config import ReviewConfigView

        view = ReviewConfigView(cfg)
        view.resize(1000, 900)
        view.show()
        _pump(app)
        view.refresh_for_dataverse()
        _pump(app)

        tree = view._field_tree
        report.check(tree.columnCount() == 3, "the table has three columns")
        report.check(tree.isHeaderHidden(), "the header band is not painted")
        report.check(
            [tree.headerItem().text(i) for i in range(3)] == ["Field", "Level", "Check"],
            "the columns are Field, Level, Check",
        )
        report.check(
            not hasattr(view, "_fields_reset_btn") and not hasattr(view, "_fields_layout"),
            "no reset control and no saved column layout",
        )

        rows = _field_rows(view)
        report.check(len(rows) > 10, "the field rows are built", f"rows={len(rows)}")

        # dv-qxpu: building the page must not build a combo per row. Two
        # shared paint faces (Level, Check) are all that exists until an
        # editor opens.
        built = tree.viewport().findChildren(QComboBox)
        report.check(
            len(built) == 2,
            "the built table carries only the two shared paint faces",
            f"combos={len(built)}",
        )
        report.check(
            all(tree.itemWidget(item, column) is None for item in rows for column in (1, 2)),
            "no row hosts a permanent cell widget",
        )

        _check_editor_geometry(view, rows, app, report)

        # One editor at a time: opening the Check editor releases Level.
        sample = rows[0]
        level = view._open_cell_editor(sample, 1)
        check = view._open_cell_editor(sample, 2)
        report.check(level is not None and check is not None, "a cell opens its editor")
        report.check(
            view._cell_combo(sample, 1) is None and view._cell_combo(sample, 2) is check,
            "opening a second cell releases the first editor",
        )
        view._close_cell_editor()
        _flush_deletes()
        report.check(
            len(tree.viewport().findChildren(QComboBox)) == 2,
            "closing the editor leaves only the two paint faces",
        )

        heights = {tree.visualItemRect(item).height() for item in rows if not item.isHidden()}
        report.check(
            heights == {40},
            "every row is 40px tall",
            f"heights={sorted(heights)}",
        )

        # No face elides its own text: the column is measured from the
        # widest item plus the themed chrome, not from the current one.
        elided = []
        for column in (1, 2):
            face = view._cell_delegate._faces.get(column)
            if face is None:
                elided.append((column, "no painted face"))
                continue
            for index in range(face.count()):
                face.setCurrentIndex(index)
                hint = face.sizeHint().width()
                if face.width() < hint:
                    elided.append((column, face.currentText(), face.width(), hint))
            face.setCurrentIndex(0)
        report.check(
            not elided,
            "no painted face elides its text",
            f"first={elided[:3]}",
        )

        bad_scroll = {}
        for width, height in ((1440, 900), (960, 720)):
            view.resize(width, height)
            _pump(app, 12)
            maximum = tree.horizontalScrollBar().maximum()
            if maximum:
                bad_scroll[f"{width}x{height}"] = maximum
            report.check(
                maximum == 0,
                f"no horizontal scrollbar at {width}x{height}",
                f"need={maximum}px",
            )
            header = tree.header()
            report.check(
                sum(header.sectionSize(i) for i in range(3)) <= tree.viewport().width(),
                f"the columns fit the viewport at {width}x{height}",
            )
            path = save_artifact(view, f"review_table_{width}x{height}.png")
            print(f"  [note] screenshot: {path}")
    finally:
        if view is not None:
            view._close_cell_editor()
            view.deleteLater()
            _pump(app, 2)
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
