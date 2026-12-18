"""Command palette: filtering, activation, shortcut display (dv-lv0m).

Every entry must map to a real command from the registry, and every command
with a chord must show it. The keyboard-only path (Ctrl+K, type, Enter) is
exercised under pytest-qt.
"""

from __future__ import annotations

import os
import re

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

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
    palette.close()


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
