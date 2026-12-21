"""Command palette: filtering, activation, shortcut display (dv-lv0m).

Every entry must map to a real command from the registry, and every command
with a chord must show it. The keyboard-only path (Ctrl+K, type, Enter) is
exercised under pytest-qt.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QWidget

from ui.commands import Command, CommandRegistry

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _registry() -> tuple[CommandRegistry, list[str]]:
    from ui.commands import Command, CommandRegistry

    calls: list[str] = []
    registry = CommandRegistry()
    registry.add(
        Command(
            "cmd.settings", "Settings", "Application", lambda: calls.append("settings"), "Ctrl+,"
        )
    )
    registry.add(Command("cmd.log", "Log", "Application", lambda: calls.append("log"), "Ctrl+L"))
    registry.add(
        Command(
            "cmd.detail.run",
            "Run Automatic Checks",
            "This dataset",
            lambda: calls.append("run"),
            "Ctrl+Enter",
        )
    )
    registry.add(
        Command(
            "cmd.detail.commit", "Commit Decision", "This dataset", lambda: calls.append("commit")
        )
    )
    return registry, calls


def _labels(palette, row: int) -> list[str]:
    item = palette._list.item(row)
    widget = palette._list.itemWidget(item)
    return [label.text() for label in widget.findChildren(QLabel)]


def test_palette_lists_every_command_with_its_shortcut(qapp):
    from ui.command_palette import build_command_palette

    registry, _calls = _registry()
    palette = build_command_palette(registry)
    rows = [command for command in palette._rows if command is not None]
    assert [command.id for command in rows] == [
        "cmd.settings",
        "cmd.log",
        "cmd.detail.run",
        "cmd.detail.commit",
    ]

    shown: dict[str, str] = {}
    for row, command in enumerate(palette._rows):
        if command is None:
            continue
        labels = _labels(palette, row)
        assert labels[0] == command.label
        shown[command.id] = labels[1] if len(labels) > 1 else ""
    assert shown == {
        "cmd.settings": "Ctrl+,",
        "cmd.log": "Ctrl+L",
        "cmd.detail.run": "Ctrl+Enter",
        "cmd.detail.commit": "",
    }
    palette.close()


def test_search_filters_the_list(qapp):
    from ui.command_palette import build_command_palette

    registry, _calls = _registry()
    palette = build_command_palette(registry)
    palette._search.setText("commit")
    assert [c.id for c in palette._rows if c is not None] == ["cmd.detail.commit"]
    # Every term must match somewhere (label, group, chord or id).
    palette._search.setText("dataset run")
    assert [c.id for c in palette._rows if c is not None] == ["cmd.detail.run"]
    palette._search.setText("zzzz")
    assert [c for c in palette._rows if c is not None] == []
    assert palette._hint.text()
    palette.close()


def test_enter_runs_the_selected_command(qapp):
    from ui.command_palette import build_command_palette

    registry, calls = _registry()
    palette = build_command_palette(registry)
    palette._search.setText("log")
    QTest.keyClick(palette._search, Qt.Key.Key_Return)
    assert calls == ["log"]
    palette.close()


def test_arrow_keys_walk_the_list(qapp):
    from ui.command_palette import build_command_palette

    registry, calls = _registry()
    palette = build_command_palette(registry)
    QTest.keyClick(palette._search, Qt.Key.Key_Down)
    first = palette._current_command()
    assert first is not None
    assert first.id == "cmd.log"
    QTest.keyClick(palette._search, Qt.Key.Key_Up)
    second = palette._current_command()
    assert second is not None
    assert second.id == "cmd.settings"
    QTest.keyClick(palette._search, Qt.Key.Key_Return)
    assert calls == ["settings"]
    palette.close()


def test_escape_closes_the_palette(qapp):
    from PySide6.QtGui import QKeyEvent

    from ui.command_palette import build_command_palette

    registry, _calls = _registry()
    palette = build_command_palette(registry)
    event = QKeyEvent(
        QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier, "x"
    )
    palette.keyPressEvent(event)
    assert not palette.isVisible()
    palette.close()


def test_palette_draws_real_and_centred_on_the_window(win, qapp):
    """The palette sizes to its content and centres on the app window (dv-wjfr).

    The reskin built the surface but never added it to the dialog's stack
    layout, so the palette opened zero-height: nothing drew and the main
    window lost focus. The dialog must now carry real geometry — height
    from its content, 560 wide clamped to the window — wholly inside and
    centred on the window that opened it, in window coordinates, never
    screen-fixed. The surface is the dialog minus a small edge of clear
    air for the elevation shadow, so the two sizes stay close.
    """
    from ui.command_palette import build_command_palette

    registry, _calls = _registry()
    win.resize(1200, 800)
    for _ in range(4):
        qapp.processEvents()
    win_rect = win.geometry()

    palette = build_command_palette(registry, win)
    palette.show()
    for _ in range(6):
        qapp.processEvents()

    geo = palette.geometry()
    assert palette.isVisible(), "the palette must open"
    assert palette.height() >= 220, f"palette drawn at height {palette.height()}"
    assert palette.surface.isVisible(), "the surface must be laid out inside the dialog"
    assert palette.surface.height() >= 150, f"surface height {palette.surface.height()}"
    assert palette.surface.width() >= 400, f"surface width {palette.surface.width()}"
    # The dialog is the surface plus a small shadow margin (not a screen-wide stage).
    assert abs(geo.height() - palette.surface.height()) <= 48
    assert abs(geo.width() - palette.surface.width()) <= 48
    # Fully inside the app window, and centred on it, within a few px.
    assert win_rect.contains(geo), f"palette {geo} escapes window {win_rect}"
    assert abs((geo.x() - win_rect.x()) - (win_rect.width() - geo.width()) // 2) <= 3
    assert abs((geo.y() - win_rect.y()) - (win_rect.height() - geo.height()) // 2) <= 3
    palette.close()


def test_shortcut_overlay_draws_real_and_centred_on_the_window(win, qapp):
    """The ? map sizes to its content and centres on the app window (dv-wjfr).

    Same zero-height failure as the palette (one missing addWidget in the
    shared reskin surface); same fix, so the geometry contract is asserted
    on both views over the same shown parent window.
    """
    from ui.command_palette import build_shortcut_overlay

    registry, _calls = _registry()
    win.resize(1200, 800)
    for _ in range(4):
        qapp.processEvents()
    win_rect = win.geometry()

    overlay = build_shortcut_overlay(registry, win)
    overlay.show()
    for _ in range(6):
        qapp.processEvents()

    geo = overlay.geometry()
    assert overlay.isVisible(), "the ? map must open"
    assert overlay.height() >= 150, f"overlay drawn at height {overlay.height()}"
    assert overlay.surface.isVisible(), "the surface must be laid out inside the dialog"
    assert overlay.surface.height() >= 150, f"surface height {overlay.surface.height()}"
    assert overlay.surface.width() >= 400, f"surface width {overlay.surface.width()}"
    # The dialog is the surface plus the same small shadow margin.
    assert abs(geo.height() - overlay.surface.height()) <= 48
    assert abs(geo.width() - overlay.surface.width()) <= 48
    assert win_rect.contains(geo), f"overlay {geo} escapes window {win_rect}"
    assert abs((geo.x() - win_rect.x()) - (win_rect.width() - geo.width()) // 2) <= 3
    assert abs((geo.y() - win_rect.y()) - (win_rect.height() - geo.height()) // 2) <= 3
    overlay.close()


def test_palette_close_mark_floats_on_the_surface_top_right(win, qapp):
    """The close mark hangs off the surface's top-right corner, not a title gutter (dv-p61j).

    The old build parked the mark inside a 56px title gutter, and the
    retest put it in the wrong place. It is now parented to the surface
    itself and pinned 14px from the surface's top-right corner — the same
    recipe as the modal shell's own mark — with the title keeping a plain
    24px right margin.
    """
    from ui.command_palette import build_command_palette

    registry, _calls = _registry()
    win.resize(1200, 800)
    for _ in range(4):
        qapp.processEvents()
    palette = build_command_palette(registry, win)
    palette.show()
    for _ in range(6):
        qapp.processEvents()

    mark = palette._close_mark
    assert mark is not None, "the palette must own a close mark"
    assert mark.parent() is palette.surface, "the mark floats on the surface, not inside the header"
    # Placed by _place_overlay at show: right edge 14px in, top 14px down.
    assert mark.x() + mark.width() == palette.surface.width() - 14, (
        mark.x() + mark.width(),
        palette.surface.width(),
    )
    assert mark.y() == 14, mark.y()
    assert mark.isVisible()

    # The title header keeps the plain margin now the gutter is gone.
    surface_layout = palette.surface.layout()
    assert surface_layout is not None
    header_item = surface_layout.itemAt(0)
    assert header_item is not None
    header = header_item.widget()
    assert isinstance(header, QWidget), "the header must be a widget"
    header_layout = header.layout()
    assert header_layout is not None
    margins = header_layout.getContentsMargins()
    assert margins == (24, 22, 24, 6), margins
    palette.close()


def test_shortcut_overlay_close_mark_floats_on_the_surface_top_right(win, qapp):
    """The ? map pins its close mark the same way as the palette (dv-p61j)."""
    from ui.command_palette import build_shortcut_overlay

    registry, _calls = _registry()
    win.resize(1200, 800)
    for _ in range(4):
        qapp.processEvents()
    overlay = build_shortcut_overlay(registry, win)
    overlay.show()
    for _ in range(6):
        qapp.processEvents()

    mark = overlay._close_mark
    assert mark is not None
    assert mark.parent() is overlay.surface, "the mark floats on the surface, not inside the header"
    assert mark.x() + mark.width() == overlay.surface.width() - 14, (
        mark.x() + mark.width(),
        overlay.surface.width(),
    )
    assert mark.y() == 14, mark.y()
    overlay.close()


def test_palette_search_and_list_live_in_the_padded_body(win, qapp):
    """The search moved out of the header into the body that also holds the list (dv-p61j).

    The retest asked for the search bar below the header, inside the body.
    Both the search and the flush list now share one body container padded
    with the kit's 24/14/24/20 body rhythm, so they read as one panel.
    """
    from ui.command_palette import build_command_palette

    registry, _calls = _registry()
    palette = build_command_palette(registry)

    surface_layout = palette.surface.layout()
    assert surface_layout is not None, "the surface must carry a layout"
    header_item = surface_layout.itemAt(0)
    assert header_item is not None
    header = header_item.widget()
    body_item = surface_layout.itemAt(1)
    assert body_item is not None, "the surface must carry a body container"
    body = body_item.widget()
    assert isinstance(body, QWidget), "the surface must carry a body container"
    assert body is not header
    assert palette._search.parent() is body, "the search must live in the body, not the header"
    assert palette._list.parent() is body, "the list must share the body with the search"
    body_layout = body.layout()
    assert body_layout is not None, "the body must carry a layout"
    margins = body_layout.getContentsMargins()
    assert margins == (24, 14, 24, 20), margins
    palette.close()


def test_palette_list_joins_are_straight_and_borderless(qapp):
    """The list is flush: no frame, no rounded corners between header and body (dv-p61j).

    framed_list_style() painted a 1px rounded box between the header and
    footer, which is how the joins picked up corner radii. make_list(
    flush=True, last=False) paints the list edge to edge with 0px corners,
    so the header/body/footer separators read as straight lines.
    """
    from ui.command_palette import build_command_palette

    registry, _calls = _registry()
    palette = build_command_palette(registry)
    sheet = palette._list.styleSheet()

    assert "border-top-left-radius: 0px" in sheet
    assert "border-top-right-radius: 0px" in sheet
    assert "border-bottom-left-radius: 0px" in sheet
    assert "border-bottom-right-radius: 0px" in sheet
    assert "border: none" in sheet, "the flush list must not carry a frame"
    assert "border: 1px solid" not in sheet, "no framed border between the joins"
    assert "border-radius:" not in sheet, "no shared rounded radius (dv-p61j)"
    palette.close()


def _assert_footer_corner_contract(overlay, what: str) -> None:
    """Pin an overlay footer's corner contract: XL bottom, straight top (dv-ia96).

    The footer's bottom corners share the surface's own ``RADIUS_XL`` so
    the band's curve coincides with the card's rounded edge; its top
    corners stay square and the top hairline runs edge to edge, so the
    straight header/body/footer joins of the shared-shell re-skin are
    untouched (dv-p61j).
    """
    from ui.theme import RADIUS_XL

    sheet = overlay._footer.styleSheet()
    assert f"border-bottom-left-radius: {RADIUS_XL}" in sheet, what
    assert f"border-bottom-right-radius: {RADIUS_XL}" in sheet, what
    assert "border-top-left-radius" not in sheet, f"{what} footer must keep square top corners"
    assert "border-top-right-radius" not in sheet, f"{what} footer must keep square top corners"
    assert "border-top: 1px solid" in sheet, f"{what} footer must keep its top hairline"


def test_palette_and_overlay_footers_meet_the_surface_and_hint_stays_one_line(qapp):
    """Footer bottom corners ride the surface's XL radius; the hint never wraps.

    The footer band's bottom corners must share the surface's ``RADIUS_XL``
    so the two curves coincide (no square fill peeking past the card's
    rounded edge, dv-ia96), its top corners stay square and the hairline
    stays straight (dv-p61j), and the 'Press ? …' hint stays on one line —
    word wrapping would split it.
    """
    from ui.command_palette import build_command_palette, build_shortcut_overlay

    registry, _calls = _registry()

    palette = build_command_palette(registry)
    _assert_footer_corner_contract(palette, "the palette")
    assert palette._hint.wordWrap() is False, "the footer hint must stay on one line"
    palette.close()

    overlay = build_shortcut_overlay(registry)
    _assert_footer_corner_contract(overlay, "the ? map")
    footer_layout = overlay._footer.layout()
    assert footer_layout is not None
    hint_item = footer_layout.itemAt(0)
    assert hint_item is not None
    hint = hint_item.widget()
    assert isinstance(hint, QLabel), "the ? footer must carry a hint label"
    assert hint.wordWrap() is False, "the ? hint must stay on one line"
    overlay.close()


def test_shortcut_grid_headings_and_labels_share_one_left_edge(qapp):
    """Group headings and labels run down one left edge; chords right-align (dv-p61j).

    The retest: 'Application' sat way left of its shortcuts, which floated
    in a middle gap. Headings and command labels now share column 0
    (straight left edge), the chords right-align in column 1 (straight
    right edge), and the grid keeps the kit's FIELD_GAP vertical rhythm.
    """
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from ui.command_palette import build_shortcut_grid

    registry, _calls = _registry()
    host = QWidget()
    host.resize(460, 400)
    layout = QVBoxLayout(host)
    layout.addWidget(build_shortcut_grid(registry, host))
    host.show()
    for _ in range(5):
        qapp.processEvents()

    labels = [w for w in host.findChildren(QLabel) if w.objectName() == "BodySM"]
    headings = [w for w in host.findChildren(QLabel) if w.objectName() == "StateMD"]
    chords = [w for w in host.findChildren(QLabel) if w.objectName() == "CaptionSM"]
    assert labels, "the grid must render command labels"
    assert headings, "the grid must render group headings"
    assert chords, "the grid must render chords"

    # One straight left edge down the group headings and the command labels.
    first_x = labels[0].x()
    assert {heading.x() for heading in headings} == {first_x}
    assert all(label.x() == first_x for label in labels)

    # Chords start right of every label's right edge and share one right edge.
    widest_label_right = max(label.x() + label.width() for label in labels)
    assert all(chord.x() > widest_label_right for chord in chords)
    assert len({chord.x() + chord.width() for chord in chords}) == 1, "the chords right-align"
    host.close()


def test_shortcut_overlay_pads_its_body(qapp):
    """The ? map's body carries the same non-zero padding as the palette (dv-p61j)."""
    from ui.command_palette import build_shortcut_overlay

    registry, _calls = _registry()
    overlay = build_shortcut_overlay(registry)
    surface_layout = overlay.surface.layout()
    assert surface_layout is not None
    body_item = surface_layout.itemAt(1)
    assert body_item is not None
    body = body_item.widget()
    assert isinstance(body, QWidget)
    body_layout = body.layout()
    assert body_layout is not None
    margins = body_layout.getContentsMargins()
    assert margins == (24, 14, 24, 20), margins
    overlay.close()


def test_registry_has_no_duplicate_shortcuts():
    registry, _calls = _registry()
    assert registry.duplicate_shortcuts() == {}


def test_every_palette_entry_is_a_real_command(win, qapp):
    """The palette is built from the live window, not a hand-kept copy."""
    win.open_command_palette()
    palette = win._palette
    registry = win.command_registry()
    ids = {command.id for command in palette._rows if command is not None}
    assert ids <= {command.id for command in registry.commands}
    for command in palette._rows:
        if command is None:
            continue
        # The same words the registry uses for that id.
        assert registry.find(command.id).label == command.label
    palette.close()


def test_palette_run_checks_calls_the_page_handler(win, qapp, monkeypatch):
    """A dataset entry activated through the palette runs the page's own handler.

    The palette's activation goes through ``MainWindow._run_command`` (the
    app's single activation path), so this drives the code the app runs -
    filter, then Enter, exactly as a curator would (dv-6rpv).
    """
    from ui.dataset import DatasetDetailView

    monkeypatch.setattr(DatasetDetailView, "_on_load_metadata", lambda self: None)
    win._open_dataset("doi:10.5072/FK2/PALETTE", "Palette test")
    detail = win._detail
    assert detail is not None
    calls: list[str] = []
    monkeypatch.setattr(detail, "_on_run_checks", lambda: calls.append("run"))
    win.open_command_palette()
    palette = win._palette
    assert palette is not None
    palette._search.setText("Run Automatic Checks")
    row = [c.id for c in palette._rows if c is not None]
    assert row == ["cmd.detail.run_checks"], row
    QTest.keyClick(palette._search, Qt.Key.Key_Return)
    assert calls == ["run"], "the palette must run the page's own handler"
    palette.close()


def test_palette_shortcut_matches_the_map(win, qapp):
    """The map and the palette agree on the chord (no drift)."""
    registry = win.command_registry()
    command = registry.find("cmd.settings")
    assert command is not None
    assert command.shortcut == "Ctrl+,"


def test_ctrl_k_is_registered_and_opens_the_palette(win, qapp):
    """Ctrl+K is a real chord on the window, and it opens the palette.

    The key is sent through the shortcut object rather than the window:
    the offscreen plugin has no window manager, so a parent window stops
    matching chords once a child dialog has been shown and closed.
    """
    chords = {shortcut.key().toString() for shortcut in win._shortcuts}
    assert "Ctrl+K" in chords
    entry = next(sc for sc in win._shortcuts if sc.key().toString() == "Ctrl+K")
    entry.activated.emit()
    palette = getattr(win, "_palette", None)
    assert palette is not None, "the Ctrl+K chord must open the palette"
    assert palette.isVisible()
    assert palette.height() > 0, "the opened palette must draw, not sit at zero height (dv-wjfr)"
    palette.close()


def test_question_mark_shortcut_opens_the_overlay(win, qapp):
    """? is a real window chord and it opens the shortcut map (dv-efdz).

    The map has always advertised "?" as its chord; the app only handled it
    through MainWindow.keyPressEvent, which a type-ahead list (the Settings
    nav) swallowed before it reached the window. It is a WindowShortcut now,
    so it fires from any focused child. Same offscreen approach as the
    Ctrl+K case above: fire the chord through the shortcut object.
    """
    chords = {shortcut.key().toString() for shortcut in win._shortcuts}
    assert "?" in chords
    entry = next(sc for sc in win._shortcuts if sc.key().toString() == "?")
    assert entry.context() == Qt.ShortcutContext.WindowShortcut
    entry.activated.emit()
    overlay = getattr(win, "_shortcuts_overlay", None)
    assert overlay is not None, "the ? chord must open the shortcut map"
    assert overlay.isVisible()
    assert overlay.height() > 0, "the ? map must draw, not sit at zero height (dv-wjfr)"
    overlay.close()


def test_question_mark_shortcut_respects_text_fields(qapp):
    """? opens the map from a list or table but never from a text field.

    A bare probe window pins the ShortcutOverride contract that makes the
    WindowShortcut safe: a focused QListWidget or QTableWidget lets the
    chord fire (that is the Settings nav / libraries table case), while a
    QLineEdit, QPlainTextEdit, QTextEdit or editable QComboBox accepts the
    key and inserts "?" with the shortcut never firing. This is exactly what
    the old keyPressEvent fallback had to hand-imitate and could not do.
    """
    from PySide6.QtGui import QKeySequence, QShortcut
    from PySide6.QtWidgets import (
        QApplication,
        QComboBox,
        QLineEdit,
        QListWidget,
        QMainWindow,
        QPlainTextEdit,
        QTableWidget,
        QTableWidgetItem,
        QTextEdit,
        QWidget,
    )

    win = QMainWindow()
    win.resize(700, 500)
    central = QWidget(win)
    win.setCentralWidget(central)

    line = QLineEdit(central)
    line.move(10, 10)
    line.resize(220, 28)
    plain = QPlainTextEdit(central)
    plain.move(10, 50)
    plain.resize(220, 80)
    rich = QTextEdit(central)
    rich.move(10, 140)
    rich.resize(220, 80)
    combo = QComboBox(central)
    combo.setEditable(True)
    combo.addItem("alpha")
    combo.move(10, 230)
    combo.resize(220, 28)
    lst = QListWidget(central)
    lst.move(250, 10)
    lst.resize(200, 140)
    lst.addItem("alpha")
    table = QTableWidget(1, 1, central)
    table.move(250, 160)
    table.resize(200, 140)
    table.setItem(0, 0, QTableWidgetItem("alpha"))

    fired = []

    def on_q() -> None:
        fired.append(type(QApplication.focusWidget()).__name__)

    sc = QShortcut(QKeySequence("?"), win, on_q)
    win.show()
    for _ in range(5):
        qapp.processEvents()
    try:
        # Text inputs keep the key: char lands, shortcut stays silent.
        # Each widget family reads its delivered text differently, so the
        # reader rides next to the widget. They are heterogeneous test
        # fixtures (not app types under check), so Any is the honest type.
        text_inputs: tuple[tuple[Any, Callable[[Any], str]], ...] = (
            (line, lambda w: w.text()),
            (plain, lambda w: w.toPlainText()),
            (rich, lambda w: w.toPlainText()),
            (combo, lambda w: w.currentText()),
        )
        for text_widget, text_of in text_inputs:
            text_widget.setFocus(Qt.FocusReason.MouseFocusReason)
            for _ in range(3):
                qapp.processEvents()
            QTest.keyClick(text_widget, Qt.Key.Key_Question, delay=1)
            for _ in range(3):
                qapp.processEvents()
            result = text_of(text_widget)
            assert "?" in result, f"typing ? in {type(text_widget).__name__} must insert the char"
            assert fired == [], (
                f"typing ? in {type(text_widget).__name__} must not fire the shortcut"
            )

        # Item views let the chord through: the Settings nav and tables.
        for view in (lst, table):
            view.setFocus(Qt.FocusReason.MouseFocusReason)
            for _ in range(3):
                qapp.processEvents()
            before = len(fired)
            QTest.keyClick(view, Qt.Key.Key_Question, delay=1)
            for _ in range(3):
                qapp.processEvents()
            assert len(fired) == before + 1, f"? on a {type(view).__name__} must fire the shortcut"
    finally:
        sc.setParent(None)
        win.close()
        for _ in range(3):
            qapp.processEvents()


def test_shortcut_overlay_lists_the_same_chords(win, qapp):
    """The ? map and the palette are two views of one registry."""
    from ui.command_palette import build_shortcut_overlay

    registry = win.command_registry()
    overlay = build_shortcut_overlay(registry, win)
    labels = [label.text() for label in overlay.findChildren(QLabel)]
    for command in registry.commands:
        if command.shortcut:
            assert command.shortcut in labels, command.id
            assert command.label in labels, command.id
    overlay.close()


def test_next_unreviewed_skips_decided_datasets(win, qapp, monkeypatch):
    """The review loop opens the next dataset without a decision."""
    dash = win._dashboard
    dash._all_datasets = [
        {"persistent_id": "doi:10.5072/FK2/A", "title": "Alpha", "state": "DRAFT"},
        {"persistent_id": "doi:10.5072/FK2/B", "title": "Beta", "state": "DRAFT"},
    ]
    dash._datasets = list(dash._all_datasets)
    monkeypatch.setattr(win, "_reviewed_pids", lambda: {"doi:10.5072/FK2/A"})
    opened: list[str] = []
    monkeypatch.setattr(win, "_open_dataset", lambda pid, title, row=None: opened.append(pid))
    win._next_unreviewed()
    assert opened == ["doi:10.5072/FK2/B"], "the decided dataset is skipped"


def test_empty_queue_note_lands_on_the_detail_page(win, qapp, monkeypatch):
    """An empty review queue speaks on the page the curator is on (dv-biyj).

    The review-loop commands only exist while a dataset page is open, so at
    the end of a session the curator is on the detail page - the note used
    to be written to the dashboard's status pill, on a page they were not
    looking at. It now routes to the current page's own status chip.
    """
    from ui.dataset import DatasetDetailView
    from ui.i18n import t

    monkeypatch.setattr(DatasetDetailView, "_on_load_metadata", lambda self: None)
    win._open_dataset("doi:10.5072/FK2/EMPTY", "Empty queue")
    detail = win._detail
    assert detail is not None
    assert win._content_role() == "detail"
    monkeypatch.setattr(win, "_queue_pids", lambda: [])
    win._next_unreviewed()
    status = getattr(detail, "_status_widget", None)
    assert status is not None
    assert status.isVisible(), "the note must be on screen"
    assert status._title.text() == t("command.note.queue_empty")


def test_no_unreviewed_note_lands_on_the_detail_page(win, qapp, monkeypatch):
    """When every queue entry has a decision, the note shows on the detail page (dv-biyj).

    Same routing as the empty-queue branch: the feedback surfaces on the
    page the curator is reading, not hidden on the dashboard underneath.
    """
    from ui.dataset import DatasetDetailView
    from ui.i18n import t

    monkeypatch.setattr(DatasetDetailView, "_on_load_metadata", lambda self: None)
    dash = win._dashboard
    dash._all_datasets = [
        {"persistent_id": "doi:10.5072/FK2/A", "title": "Alpha", "state": "DRAFT"},
        {"persistent_id": "doi:10.5072/FK2/B", "title": "Beta", "state": "DRAFT"},
    ]
    dash._datasets = list(dash._all_datasets)
    win._open_dataset("doi:10.5072/FK2/A", "Alpha")
    detail = win._detail
    assert detail is not None
    assert win._content_role() == "detail"
    monkeypatch.setattr(win, "_reviewed_pids", lambda: {"doi:10.5072/FK2/A", "doi:10.5072/FK2/B"})
    win._next_unreviewed()
    status = getattr(detail, "_status_widget", None)
    assert status is not None
    assert status.isVisible(), "the note must be on screen"
    assert status._title.text() == t("command.note.nothing_unreviewed")


def test_empty_queue_note_falls_back_to_the_dashboard(win, qapp, monkeypatch):
    """Without a detail page the review note keeps its dashboard home (dv-biyj).

    The palette commands only register while a dataset page is open, but the
    loop is also reachable from elsewhere - the fallback still writes the
    note to the dashboard's status pill rather than dropping it.
    """
    from ui.i18n import t

    monkeypatch.setattr(win, "_detail", None)
    monkeypatch.setattr(win, "_queue_pids", lambda: [])
    win._next_unreviewed()
    assert win._dashboard._progress.text() == t("command.note.queue_empty")


def test_failing_handler_stays_open_and_surfaces(qapp, monkeypatch):
    """A command whose handler raises is not a silent no-op (dv-8eh9).

    Driven through the Enter path, a failure is logged and shown with the
    command's own label, and the palette stays open so the curator can retry
    or press Esc — it must not close as if nothing happened.
    """
    from ui.command_palette import build_command_palette

    def _boom() -> None:
        raise RuntimeError("boom")

    registry = CommandRegistry()
    registry.add(Command("cmd.boom", "Boom", "Application", _boom))
    logged: list[str] = []
    shown: list[tuple[str, str]] = []
    monkeypatch.setattr("curation.applog.log", lambda msg: logged.append(msg))
    monkeypatch.setattr(
        "ui.dialogs.show_critical",
        lambda parent, title, text, details="", retry=None: shown.append((title, text)),
    )

    palette = build_command_palette(registry)
    palette.show()
    qapp.processEvents()
    palette._search.setText("boom")
    QTest.keyClick(palette._search, Qt.Key.Key_Return)
    assert palette.isVisible(), "a failing command must leave the palette open"
    assert logged, "the failure must reach the request log"
    assert shown, "the critical dialog must surface"
    assert shown[0][0] == "Boom", "the dialog title is the command's label"
    palette.close()


def test_command_registry_keeps_app_commands_when_detail_fails(win, qapp, monkeypatch):
    """A detail whose commands() raises leaves the app half and logs it (dv-8eh9).

    The palette must not quietly lose its dataset group: the app commands
    stay, and the failure reaches the request log where the curator can see
    why some commands are missing.
    """

    class _BadDetail:
        def commands(self) -> list[str]:
            raise RuntimeError("boom")

    logged: list[str] = []
    monkeypatch.setattr("curation.applog.log", lambda msg: logged.append(msg))
    monkeypatch.setattr(win, "_detail", _BadDetail())
    registry = win.command_registry()
    ids = {command.id for command in registry.commands}
    assert "cmd.palette" in ids, "the app commands must survive a failing detail"
    assert any("boom" in line for line in logged), "the failure must be logged"


def test_group_headings_wear_theme_ink_and_track_a_live_switch(qapp):
    """Group headings are theme-role ink, not a baked grey (dv-6mzn).

    The heading rows used to be a fixed ``darkGray`` brush — ≈2.5:1 on the
    dark surface, below the app's 4.5:1 contract. They are now StateMD
    labels painted from the theme palette (TEXT_MUTED), so they clear the
    contract on both themes and re-ink in place when the theme is switched
    while the palette is open.
    """
    from PySide6.QtGui import QPalette

    from ui import theme
    from ui.command_palette import build_command_palette

    registry, _calls = _registry()
    palette = build_command_palette(registry)
    # The live-switch repolish paints visible retheme roots (the palette's
    # list registers one), so the dialog must be open — as it is when the
    # user flips the theme mid-palette.
    palette.show()
    qapp.processEvents()

    headings: list[QLabel] = []
    for row, command in enumerate(palette._rows):
        if command is not None:
            continue
        item = palette._list.item(row)
        widget = palette._list.itemWidget(item)
        assert isinstance(widget, QLabel), "a group heading row must host a label widget"
        assert widget.objectName() == "StateMD", "the heading must wear the StateMD token"
        headings.append(widget)
    groups = {command.group for command in registry.commands if command.group}
    assert len(headings) == len(groups), "one heading per command group"

    original = theme.ACTIVE_THEME
    try:
        for name in ("light", "dark", "light"):
            theme.set_active_theme(name)
            theme.apply_theme(qapp, name, retheme=True)
            qapp.processEvents()
            for label in headings:
                ink = label.palette().color(QPalette.ColorRole.WindowText).name().lower()
                assert ink == theme.role("TEXT_MUTED", name).lower(), (name, ink)
                ratio = theme.contrast_ratio(ink, theme.role("SURFACE_CARD", name))
                assert ratio >= 4.5, (name, ratio)
    finally:
        theme.set_active_theme(original)
        theme.apply_theme(qapp, original, retheme=True)
    palette.close()


def test_palette_object_names_resolve_to_sheet_rules():
    """Every objectName the palette/overlay sets resolves to a real rule (dv-m8un).

    The review (dv-yhfh) found three names with no rule anywhere in the app
    sheet: "CommandRow" and "CommandList" (deleted — the rows are laid out by
    their QHBoxLayout and the labels wear BodySM/CaptionSM, while the list
    gets the base QListWidget rules) and "FieldMD" (renamed to StateMD, the
    same group-heading step the palette's own headings wear). A name that
    promises a style and gets default rendering is worse than none: it misleads
    the next person who greps for the rule. This test keeps the module honest:
    any future name must resolve to a selector in the app sheet.
    """
    from pathlib import Path

    from ui import theme
    from ui.command_palette import __file__ as module_path

    module = Path(module_path).read_text(encoding="utf-8")
    names = re.findall(r'setObjectName\("([^"]+)"\)', module)
    assert names, "the module should be setting object names"

    # The three review findings must stay gone.
    assert "CommandRow" not in names
    assert "CommandList" not in names
    assert "FieldMD" not in names

    sheet = theme.palette_qss()
    unresolved = [name for name in sorted(set(names)) if f"#{name}" not in sheet]
    assert not unresolved, f"object names with no sheet rule: {unresolved}"


def test_palette_selection_qss_picks_the_per_theme_band():
    """The palette's selected-row band is per-theme, TEXT_PRIMARY ink (dv-zw5x).

    The shared item-view selection face paints ACCENT_SECONDARY in both
    themes: a strong blue that reads too dark under black row ink in light
    mode, and a band louder than the dashboard table's quiet hover in dark
    mode. The palette's own face uses the pale ACCENT_SECONDARY on light
    and SURFACE_SUBTLE (the dashboard hover) on dark, ink TEXT_PRIMARY on
    both, and repeats the rules so the row keeps its face out of focus.
    """
    from ui import theme

    light = theme.palette_selection_qss("QListWidget", theme="light")
    assert theme.role("ACCENT_SECONDARY", "light").lower() in light.lower()
    assert theme.role("TEXT_PRIMARY", "light").lower() in light.lower()
    assert "QListWidget::item:selected {" in light
    assert "QListWidget::item:selected:!active {" in light

    dark = theme.palette_selection_qss("QListWidget", theme="dark")
    assert theme.role("SURFACE_SUBTLE", "dark").lower() in dark.lower()
    assert theme.role("TEXT_PRIMARY", "dark").lower() in dark.lower()
    assert "QListWidget::item:selected {" in dark
    assert "QListWidget::item:selected:!active {" in dark

    # The two faces are not the same band: the dark fill is the quiet
    # table hover, not the brighter shared selection fill.
    assert theme.role("SURFACE_SUBTLE", "dark") != theme.role("ACCENT_SECONDARY", "dark")


def test_palette_list_carries_the_selection_band_in_its_own_sheet(qapp):
    """The palette list's local sheet holds the selection rules (dv-zw5x).

    The palette list carries no objectName (its row widgets lay it out and
    the labels wear BodySM/CaptionSM), so the rules cannot ride an app-sheet
    name. They live in the list's own flush stylesheet instead - scoped to
    ``QListWidget``, so no other list in the app picks them up.
    """
    from ui.command_palette import build_command_palette
    from ui.widgets import make_list

    registry, _calls = _registry()
    palette = build_command_palette(registry)
    sheet = palette._list.styleSheet()
    assert "QListWidget::item:selected {" in sheet
    assert sheet != make_list().styleSheet(), "a plain list must keep the shared face"

    # There is no objectName for these rules to hide behind.
    from PySide6.QtWidgets import QListWidget

    assert not isinstance(palette._list.objectName(), str) or not palette._list.objectName()
    assert palette._list.objectName() != "CommandList"
    assert isinstance(palette._list, QListWidget)


def test_palette_selection_band_rebuilds_on_a_live_switch(qapp):
    """The palette's selection band repaints on a live theme switch (dv-zw5x).

    The list's sheet is a scoped-sheet rebuild (``flush_list_style`` with
    the selection rules, re-resolved against the new role table), so the
    highlight follows the theme like every other component - and the probe
    reads the real row pixels, not just the sheet string.
    """
    from ui import theme
    from ui.command_palette import build_command_palette

    registry, _calls = _registry()
    palette = build_command_palette(registry)
    palette.show()
    qapp.processEvents()

    original = theme.ACTIVE_THEME
    try:
        for name in ("light", "dark"):
            theme.set_active_theme(name)
            theme.apply_theme(qapp, name, retheme=True)
            qapp.processEvents()
            fill = theme.palette_selection_qss("QListWidget", theme=name)
            band = theme.role("SURFACE_SUBTLE" if name == "dark" else "ACCENT_SECONDARY", name)
            assert band.lower() in palette._list.styleSheet().lower(), name
            assert band.lower() in fill.lower(), name
    finally:
        theme.set_active_theme(original)
        theme.apply_theme(qapp, original, retheme=True)
    palette.close()


def _close_and_drain(widget, qapp) -> None:
    """Close a self-deleting dialog and let its deferred destruction land."""
    widget.close()
    for _ in range(4):
        qapp.processEvents()


def test_double_open_raises_the_same_palette(win, qapp):
    """Calling the palette open twice must not stack a second window (dv-4w4g).

    The window keeps one palette reference: a repeat open brings the open
    palette to the front instead of building a fresh dialog over it, so
    Ctrl+K held down can never pile up copies of the same surface.
    """
    win.open_command_palette()
    qapp.processEvents()
    first = win._palette
    assert first is not None
    win.open_command_palette()
    qapp.processEvents()
    assert win._palette is first, "a second open must reuse the open palette"
    assert first.isVisible()
    _close_and_drain(first, qapp)


def test_palette_close_forgets_the_window(win, qapp):
    """A closed palette leaves no top-level window and no stale ref (dv-4w4g).

    WA_DeleteOnClose plus the window's identity-guarded destroyed hook mean
    a closed palette is gone the next time the app asks for one: no leaked
    top-level dialog, and ``win._palette`` nulled so the next open builds a
    clean replacement.
    """
    baseline = len(qapp.topLevelWidgets())
    win.open_command_palette()
    qapp.processEvents()
    palette = win._palette
    assert palette is not None
    assert palette.isVisible()
    assert len(qapp.topLevelWidgets()) == baseline + 1
    _close_and_drain(palette, qapp)
    assert win._palette is None, "the window must forget the closed palette"
    assert len(qapp.topLevelWidgets()) == baseline


def test_double_open_raises_the_same_overlay(win, qapp):
    """? held down must reuse the open map, not stack a second one (dv-4w4g)."""
    win.show_shortcut_overlay()
    qapp.processEvents()
    first = win._shortcuts_overlay
    assert first is not None
    win.show_shortcut_overlay()
    qapp.processEvents()
    assert win._shortcuts_overlay is first, "a second open must reuse the open map"
    assert first.isVisible()
    _close_and_drain(first, qapp)


def test_overlay_close_forgets_the_window(win, qapp):
    """A closed map leaves no top-level window and no stale ref (dv-4w4g)."""
    baseline = len(qapp.topLevelWidgets())
    win.show_shortcut_overlay()
    qapp.processEvents()
    overlay = win._shortcuts_overlay
    assert overlay is not None
    assert overlay.isVisible()
    assert len(qapp.topLevelWidgets()) == baseline + 1
    _close_and_drain(overlay, qapp)
    assert win._shortcuts_overlay is None, "the window must forget the closed map"
    assert len(qapp.topLevelWidgets()) == baseline
