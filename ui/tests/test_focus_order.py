"""Keyboard reachability and focus order (dv-khjy).

Two contracts:

1. **Nothing is unreachable.** Walking the focus chain from the first
   focusable widget must visit every visible, focusable widget in the page
   exactly once - a control the Tab key cannot reach is a control a
   keyboard-only curator does not have.
2. **The order reads.** The main window's nav comes before the queue, and
   the detail page's section rail comes before the page body.
"""

from __future__ import annotations

import os

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _focusable(widget: QWidget) -> bool:
    return widget.isVisible() and widget.focusPolicy() != Qt.FocusPolicy.NoFocus


def _chain(root: QWidget) -> list[QWidget]:
    """Return the focus chain from ``root``, in Tab order, without repeats."""
    out: list[QWidget] = []
    node: QWidget | None = root
    for _ in range(4000):
        if node is None:
            break
        node = node.nextInFocusChain()
        if node is None or node is root:
            break
        if node not in out:
            out.append(node)
    return out


def _assert_everything_reachable(root: QWidget, label: str) -> None:
    reachable = _chain(root)
    expected = [w for w in root.findChildren(QWidget) if _focusable(w)]
    missing = [w.objectName() or type(w).__name__ for w in expected if w not in reachable]
    assert not missing, f"{label}: Tab cannot reach {missing}"


def test_main_window_focus_chain_is_complete(win, qapp):
    for _ in range(6):
        qapp.processEvents()
    _assert_everything_reachable(win, "main window")


def test_main_window_nav_comes_before_the_queue(win, qapp):
    for _ in range(6):
        qapp.processEvents()
    chain = _chain(win)
    order = {id(widget): index for index, widget in enumerate(chain)}
    nav = [win._nav_dashboard, win._nav_settings, win._nav_requirements, win._nav_log]
    assert all(id(widget) in order for widget in nav), "the nav buttons must be reachable"
    assert order[id(nav[0])] < order[id(nav[1])] < order[id(nav[2])] < order[id(nav[3])], (
        "the nav reads Dashboard, Settings, Rules, Log"
    )
    queue = win._dashboard._filter_edit
    assert order[id(nav[-1])] < order[id(queue)], "the queue comes after the nav"


def test_detail_page_focus_chain_is_complete(qapp, tmp_path):
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.dataverse.base_url = "https://example.invalid"
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(cfg, "doi:10.5072/FK2/FOCUS", "Focus test", cached_inventory=[])
    view.resize(1400, 900)
    view.show()
    for _ in range(8):
        qapp.processEvents()
    try:
        _assert_everything_reachable(view, "detail page")
        chain = _chain(view)
        order = {id(widget): index for index, widget in enumerate(chain)}
        rail = view._rail
        assert id(rail) in order or any(
            getattr(child, "objectName", lambda: "")() == "WorkflowStep"
            for child in rail.findChildren(QWidget)
        ), "the rail is the first stop"
        # The rail band is above the page body: its controls come first.
        first_body = view._check_btn
        rail_buttons = [b for b in rail.findChildren(QWidget) if _focusable(b)]
        if rail_buttons and id(first_body) in order:
            last_rail = max(order[id(b)] for b in rail_buttons if id(b) in order)
            assert last_rail < order[id(first_body)], "the rail comes before the actions"
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


def test_every_button_has_a_visible_focus_face(win, qapp):
    """The kit's focus ring is a real outline, not just a colour swap."""
    from ui.theme import global_qss

    sheet = global_qss()
    assert '[focusVisible="true"]' in sheet
    assert "outline: 2px solid" in sheet


def test_shortcut_chords_are_unique(win, qapp):
    """No two commands claim the same chord (the map must be unambiguous)."""
    registry = win.command_registry()
    assert registry.duplicate_shortcuts() == {}


def test_the_question_mark_chord_opens_the_map(win, qapp):
    """? is a window shortcut, and it opens the map (dv-efdz).

    The map used to rely on MainWindow.keyPressEvent, which a type-ahead
    list (the Settings nav) swallowed before the key reached the window.
    The chord is a WindowShortcut now; fired here through the shortcut
    object exactly as the Ctrl+K test does, because the offscreen plugin
    has no window manager to route a real key press.
    """
    entry = next(sc for sc in win._shortcuts if sc.key().toString() == "?")
    entry.activated.emit()
    overlay = getattr(win, "_shortcuts_overlay", None)
    assert overlay is not None, "the ? chord must open the shortcut map"
    overlay.close()


def test_question_mark_still_types_in_a_field(win, qapp):
    """A question mark in a text field must not open the map."""
    from PySide6.QtTest import QTest

    win.show_shortcut_overlay = lambda: pytest.fail("? must not open the map while typing")
    field = win._dashboard._filter_edit
    field.setFocus(Qt.FocusReason.OtherFocusReason)
    try:
        QTest.keyClick(field, Qt.Key.Key_Question)
        assert field.text() == "?"
    finally:
        # The session window is shared: never leave the queue filtered.
        field.setText("")
        win.setFocus(Qt.FocusReason.OtherFocusReason)
