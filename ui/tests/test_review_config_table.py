"""Review configuration: one row shape in the rules table (dv-7zv).

Every field row is 40px with two 32px dropdowns, vertically centred, in the
fixed order Field | Level | Check. The table has no header band, no reset
control and no user column sizing, and it never needs a horizontal
scrollbar — not on a 1440x900 window, not on a 960x720 one.

The dropdowns are the only way a rule's level and its check are edited, so
these tests also pin what each one writes: the Level column writes ``level``,
the Check column writes ``handler`` (seeding the ``looks_correct`` params),
and selecting a block or group heading can never turn into "the rule I am
editing".
"""

import copy
from typing import Any

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QComboBox

LEVEL_COLUMN = 1
CHECK_COLUMN = 2


def _flush_deletes(qapp) -> None:
    """Run the deferred deletes a closed editor leaves behind."""
    qapp.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture(autouse=True)
def _close_rule_editor(win, qapp):
    """Leave no delegate editor open for the next test in the shared window."""
    yield
    rc = getattr(win, "_review_config", None)
    if rc is not None:
        rc._close_cell_editor()
        _flush_deletes(qapp)


def _pump(qapp, rounds: int = 3) -> None:
    """Drain posted events.

    Three rounds, not eight: each round is a full event-loop pass, and the
    layout work these tests wait for (a resize, a table refresh) settles in
    one or two. The extra rounds cost ~0.1 s per test across 33 tests and
    bought nothing - the assertions below are the real check.
    """
    for _ in range(rounds):
        qapp.processEvents()


def _review(win, qapp, width: int = 1440, height: int = 900):
    """Show the review page at a given window size and return the view."""
    win._show_review_config()
    win.resize(width, height)
    _pump(qapp)
    rc = win._review_config
    rc._field_tree.updateGeometry()
    rc._field_tree.header().updateGeometry()
    _pump(qapp, 2)
    return rc


def _first_row(rc: Any):
    for item in rc._iter_rows():
        return item
    raise AssertionError("the rules table has no field row")


def _open(rc: Any, item: Any, column: int):
    """Open the delegate editor on one cell and return the live dropdown.

    dv-qxpu: a cell has no dropdown until it is edited, so tests that read
    or write a cell's value go through the same editor the user gets.
    """
    combo = rc._open_cell_editor(item, column)
    assert isinstance(combo, QComboBox), f"opening column {column} made no editor"
    return combo


# -- the shape ---------------------------------------------------------------


def test_three_columns_in_field_level_check_order(win, qapp):
    rc = _review(win, qapp)
    tree = rc._field_tree
    assert tree.columnCount() == 3
    assert tree.isHeaderHidden(), "the dropdown columns label themselves (dv-7zv)"
    labels = [tree.headerItem().text(i) for i in range(3)]
    assert labels == ["Field", "Level", "Check"]


def test_no_user_column_sizing_is_left_to_reset(win, qapp):
    """Both dropdown columns are Fixed: no drag to persist, nothing to reset."""
    from PySide6.QtWidgets import QHeaderView

    rc = _review(win, qapp)
    header = rc._field_tree.header()
    assert header.sectionResizeMode(LEVEL_COLUMN) == QHeaderView.ResizeMode.Fixed
    assert header.sectionResizeMode(CHECK_COLUMN) == QHeaderView.ResizeMode.Fixed
    assert not hasattr(rc, "_fields_reset_btn")
    assert not hasattr(rc, "_fields_layout"), "no TableLayout owns this header"


def test_both_dropdowns_are_centred_in_the_row(win, qapp):
    from ui.review_config import _CELL_H_MARGIN, _CELL_V_MARGIN

    rc = _review(win, qapp)
    tree = rc._field_tree
    item = _first_row(rc)
    for column in (LEVEL_COLUMN, CHECK_COLUMN):
        combo = _open(rc, item, column)
        rect = tree.visualRect(tree.indexFromItem(item, column))
        assert combo.height() == 32
        above = combo.geometry().top() - rect.top()
        below = rect.bottom() - combo.geometry().bottom()
        left = combo.geometry().left() - rect.left()
        right = rect.right() - combo.geometry().right()
        assert above == below == _CELL_V_MARGIN, (
            f"column {column}: {above}px above, {below}px below"
        )
        assert left == right == _CELL_H_MARGIN, f"column {column}: {left}px left, {right}px right"


def test_the_table_fits_without_a_horizontal_scrollbar(win, qapp):
    for width, height in ((1440, 900), (960, 720)):
        rc = _review(win, qapp, width, height)
        tree = rc._field_tree
        assert tree.viewport().width() > 300, "the tree was never laid out"
        bar = tree.horizontalScrollBar()
        assert bar.maximum() == 0, (
            f"at {width}x{height} the rules table needs {bar.maximum()}px of "
            "horizontal scroll: the two dropdown columns must fit in the pane"
        )
        header = tree.header()
        used = sum(header.sectionSize(i) for i in range(3))
        assert used <= tree.viewport().width(), (
            f"at {width}x{height} the columns total {used}px in a "
            f"{tree.viewport().width()}px viewport"
        )


# -- what each dropdown writes ----------------------------------------------


def _with_field_row(win: Any, qapp: Any, field: Any = "dateOfDeposit"):
    """Select a schema field with no rule yet (an 'unchecked' row)."""
    rc = _review(win, qapp)
    rs = rc._current_ruleset()
    snapshot = copy.deepcopy(rs.get("field_rules") or [])
    rs["field_rules"] = [
        r
        for r in snapshot
        if not (isinstance(r, dict) and r.get("block") == "citation" and r.get("field") == field)
    ]
    rc._refresh_field_table()
    for item in rc._iter_rows():
        data = rc._row_data(item)
        if data.get("block") == "citation" and data.get("field") == field:
            return rc, snapshot, item
    rs["field_rules"] = snapshot
    raise AssertionError(f"no row for citation.{field}")


def _restore(rc: Any, snapshot: Any):
    rc._current_ruleset()["field_rules"] = snapshot
    rc._refresh_field_table()
    rc._sel_kind, rc._sel_key = "field", ""
    rc._show_template_for_selection()
    rc._clear_dirty()


def test_a_new_row_is_unchecked_with_a_hidden_params_panel(win, qapp):
    rc, snapshot, item = _with_field_row(win, qapp)
    try:
        assert _open(rc, item, LEVEL_COLUMN).currentData() == "unchecked"
        assert _open(rc, item, CHECK_COLUMN).currentData() == "nonempty"
        assert rc._params_panel.isHidden()
    finally:
        _restore(rc, snapshot)


def test_the_level_column_writes_the_rules_level(win, qapp):
    rc, snapshot, item = _with_field_row(win, qapp)
    try:
        level = _open(rc, item, LEVEL_COLUMN)
        level.setCurrentIndex(level.findData("required"))
        rules = rc._current_ruleset().get("field_rules") or []
        rule = next(
            r for r in rules if r.get("block") == "citation" and r.get("field") == "dateOfDeposit"
        )
        assert rule["level"] == "required"
        # The row now edits a real rule, so a check change is allowed.
        assert rc._row_data(item).get("rule_kind") == "rule"

        level.setCurrentIndex(level.findData("optional"))
        assert rule["level"] == "optional"

        level.setCurrentIndex(level.findData("unchecked"))
        assert not [
            r
            for r in rc._current_ruleset().get("field_rules") or []
            if r.get("field") == "dateOfDeposit"
        ], "unchecking removes the rule"
        assert rc._row_data(item).get("rule_kind") == "new"
    finally:
        _restore(rc, snapshot)


def test_the_check_column_writes_the_handler_and_seeds_params(win, qapp):
    rc, snapshot, item = _with_field_row(win, qapp)
    try:
        # On an unchecked row there is no rule to re-point at.
        check = _open(rc, item, CHECK_COLUMN)
        check.setCurrentIndex(check.findData("looks_correct"))
        assert check.currentData() == "nonempty", "the pick reverts"
        assert rc._row_data(item).get("handler") == "nonempty"

        level = _open(rc, item, LEVEL_COLUMN)
        level.setCurrentIndex(level.findData("required"))
        check = _open(rc, item, CHECK_COLUMN)
        check.setCurrentIndex(check.findData("looks_correct"))
        rule = next(
            r
            for r in rc._current_ruleset().get("field_rules") or []
            if r.get("block") == "citation" and r.get("field") == "dateOfDeposit"
        )
        assert rule["handler"] == "looks_correct"
        assert rule["params"] == {"not_common_placeholders": True}
        # The row and the live editor now point at that rule.
        assert rc._row_data(item)["handler"] == "looks_correct"
        assert check.property("handler") == "looks_correct"
        assert not rc._params_panel.isHidden()
    finally:
        _restore(rc, snapshot)


def test_editors_are_built_one_at_a_time_and_change_the_same_rule(win, qapp):
    """dv-qxpu: no per-row combos; the editor edits the row's own rule."""
    rc, snapshot, item = _with_field_row(win, qapp)
    tree = rc._field_tree
    try:
        for row in rc._iter_rows():
            for column in (LEVEL_COLUMN, CHECK_COLUMN):
                assert tree.itemWidget(row, column) is None
                assert rc._cell_combo(row, column) is None

        level = _open(rc, item, LEVEL_COLUMN)
        assert rc._cell_combo(item, LEVEL_COLUMN) is level
        visible = [c for c in tree.viewport().findChildren(QComboBox) if c.isVisible()]
        assert visible == [level], "one cell, one editor"

        # Moving to the other column releases the first editor.
        check = _open(rc, item, CHECK_COLUMN)
        assert rc._cell_combo(item, LEVEL_COLUMN) is None
        assert rc._cell_combo(item, CHECK_COLUMN) is check

        level = _open(rc, item, LEVEL_COLUMN)
        level.setCurrentIndex(level.findData("required"))
        _pump(qapp)
        _open(rc, item, CHECK_COLUMN)  # release the editor that made the rule
        level = _open(rc, item, LEVEL_COLUMN)
        assert level.currentData() == "required", "a fresh editor reads the row's rule"
        level.setCurrentIndex(level.findData("optional"))
        matching = [
            r
            for r in rc._current_ruleset().get("field_rules") or []
            if r.get("block") == "citation" and r.get("field") == "dateOfDeposit"
        ]
        assert len(matching) == 1, "reopening the cell never forks the rule"
        assert matching[0]["level"] == "optional"

        # Released editors are deleted; only the two shared paint faces and
        # the one live editor remain, not one combo per row per column.
        _flush_deletes(qapp)
        assert len(tree.viewport().findChildren(QComboBox)) <= 3
    finally:
        _restore(rc, snapshot)


def test_a_block_heading_can_never_become_the_edited_rule(win, qapp):
    rc = _review(win, qapp)
    rc._sel_kind, rc._sel_key = "field", ""
    tree = rc._field_tree
    block_item = tree.topLevelItem(0)
    assert block_item is not None
    tree.clearSelection()
    rc._select_row(block_item)
    assert rc._row_data(block_item).get("kind") == "block"
    assert rc._sel_key == "", "a block heading is not a rule"
    # Nor is there a dropdown to hijack: the heading has no cell widget,
    # and the delegate refuses to build an editor on it.
    assert tree.itemWidget(block_item, LEVEL_COLUMN) is None
    assert tree.itemWidget(block_item, CHECK_COLUMN) is None
    assert rc._open_cell_editor(block_item, LEVEL_COLUMN) is None
    assert rc._open_cell_editor(block_item, CHECK_COLUMN) is None
