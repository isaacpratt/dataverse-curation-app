"""A field row is chosen by a click, never by a hover (dv-ud0).

Two cues used to imply "this is the row being edited" without editing it:
the review tree's ``::item:hover`` band, and a selection change caused by a
pointer moving over a cell widget. Both are gone. A press on the field
name, on the padding around a dropdown, or on the painted dropdown face
makes that row the one the Response pane edits; arrow keys do too.

dv-qxpu replaced the permanent cell combos with a delegate that paints the
closed face and opens one editor on demand, so the press tests drive the
viewport's face geometry rather than a child widget.
"""

from typing import Any

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest

from ui.widgets import AppTreeWidget, _NoWheelCombo

_FIELD = "dateOfDeposit"


@pytest.fixture(autouse=True)
def _close_rule_editor(win, qapp):
    """Leave no delegate editor open for the next test in the shared window."""
    yield
    rc = getattr(win, "_review_config", None)
    if rc is not None:
        rc._close_cell_editor()
        qapp.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _press_combo(rc, combo) -> None:
    """Deliver a real MouseButtonPress to the combo's routing filter.

    QTest.mouseClick would also open the popup, and the offscreen platform
    warns when a popup grabs the keyboard. The press routing is what this
    test covers, so deliver the press event straight to the filter.
    """
    point = QPointF(combo.rect().width() / 2, combo.rect().height() / 2)
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        point,
        point,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    rc.eventFilter(combo, event)


def _press_face(rc, item, column: int) -> None:
    """Deliver a press on the painted dropdown face (viewport coordinates)."""
    tree = rc._field_tree
    rect = tree.visualRect(tree.indexFromItem(item, column))
    point = QPointF(rect.center())
    event = QMouseEvent(
        QEvent.Type.MouseButtonPress,
        point,
        point,
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    rc.eventFilter(tree.viewport(), event)


def _rows(rc: Any):
    return list(rc._iter_rows())


def _row(rc: Any, field: Any):
    for item in _rows(rc):
        if rc._row_data(item).get("field") == field:
            return item
    raise AssertionError(f"no row for {field}")


def _pump(qapp: Any, rounds: Any = 3):
    """Drain posted events; see test_review_config_table._pump for why 3."""
    for _ in range(rounds):
        qapp.processEvents()


def _show(win: Any, qapp: Any):
    win._show_review_config()
    win.resize(1440, 900)
    _pump(qapp)
    rc = win._review_config
    rc.show()
    _pump(qapp)
    return rc


def _choose(rc: Any, field: Any):
    rc._select_row(_row(rc, field))
    return rc._sel_key


def test_hover_does_not_choose_a_row(win, qapp):
    rc = _show(win, qapp)
    first = (
        _row(rc, "title")
        if any(rc._row_data(i).get("field") == "title" for i in _rows(rc))
        else _rows(rc)[0]
    )
    second = _row(rc, _FIELD)
    chosen = _choose(rc, rc._row_data(first).get("field"))
    label = rc._sel_label.text()
    before = list(rc._field_tree.selectedItems())

    tree = rc._field_tree
    for column in (0, 1, 2):
        rect = tree.visualRect(tree.indexFromItem(second, column))
        QTest.mouseMove(tree.viewport(), pos=rect.center())
        _pump(qapp)
        assert rc._sel_key == chosen, "hover retargeted the Response pane"
        assert rc._sel_label.text() == label
    assert list(rc._field_tree.selectedItems()) == before, "hover changed the selection"


def test_click_on_text_or_padding_chooses_the_row(win, qapp):
    rc = _show(win, qapp)
    other = _rows(rc)[0]
    target = _row(rc, _FIELD)
    _choose(rc, rc._row_data(other).get("field"))
    tree = rc._field_tree
    viewport = tree.viewport()

    # The field name is a plain tree cell.
    rect = tree.visualItemRect(target)
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=rect.center())
    _pump(qapp)
    assert rc._sel_key == rc._rule_sel_key("citation", _FIELD, "nonempty")

    # The padding above the check face is in the same row but outside the
    # face: it selects the row and opens nothing.
    cell = tree.visualRect(tree.indexFromItem(target, 2))
    padding = cell.center()
    padding.setY(cell.top() + 1)
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=padding)
    _pump(qapp)
    assert rc._sel_key == rc._rule_sel_key("citation", _FIELD, "nonempty")
    assert rc._cell_combo(target, 2) is None, "padding is not the face"


def test_press_on_a_dropdown_face_chooses_its_row_and_opens_it(win, qapp, monkeypatch):
    # The offscreen platform warns when a popup grabs the keyboard; the
    # press-to-editor route is what this test covers.
    monkeypatch.setattr(_NoWheelCombo, "showPopup", lambda self: None)
    rc = _show(win, qapp)
    target = _row(rc, _FIELD)
    other = _rows(rc)[0]
    _choose(rc, rc._row_data(other).get("field"))
    before = rc._row_data(target).get("level")
    assert rc._cell_combo(target, 1) is None, "the cell starts closed"

    _press_face(rc, target, 1)
    handler = str(rc._row_data(target).get("handler") or "nonempty")
    assert rc._sel_key == rc._rule_sel_key("citation", _FIELD, handler)
    _pump(qapp)
    level = rc._cell_combo(target, 1)
    assert level is not None, "a press on the face opens the editor"
    assert level.currentData() == before, "opening the picker changed the value"


def test_keyboard_navigation_follows_the_current_row(win, qapp):
    rc = _show(win, qapp)
    rows = _rows(rc)
    tree = rc._field_tree
    # _iter_rows walks a stack, so rows[-1] is the first visible field row;
    # rows[0] is the last one. Start at the top so Down has somewhere to go.
    top = rows[-1]
    rc._select_row(top)
    tree.setFocus()
    QTest.keyClick(tree, Qt.Key.Key_Down)
    _pump(qapp)
    current = tree.currentItem()
    assert current is not None
    assert current is not top, "Down moved the current row"
    data = rc._row_data(current)
    assert rc._sel_key == rc._rule_sel_key(
        str(data.get("block") or ""),
        str(data.get("field") or ""),
        str(data.get("handler") or "nonempty"),
    ), "the pane follows the keyboard's current row"
    QTest.keyClick(tree, Qt.Key.Key_Up)
    _pump(qapp)
    assert tree.currentItem() is top


def test_the_review_tree_has_no_hover_band_but_other_trees_do(win, qapp):
    rc = _show(win, qapp)
    from ui.theme import selection_qss

    assert "::item:hover" not in rc._field_tree.styleSheet()
    assert "::item:hover" in AppTreeWidget().styleSheet()  # default keeps the tint
    assert "::item:hover" in selection_qss("QTableWidget")


def test_clicking_a_check_combo_retargets_the_pane(win, qapp):
    rc = _show(win, qapp)
    target = _row(rc, _FIELD)
    other = _rows(rc)[0]
    _choose(rc, rc._row_data(other).get("field"))
    check = rc._open_cell_editor(target, 2)
    assert check is not None
    _press_combo(rc, check)
    _pump(qapp)
    assert rc._sel_key == rc._rule_sel_key("citation", _FIELD, check.currentData())
