"""Probe: the command palette and the shortcut map (dv-khjy, dv-lv0m).

The palette (Ctrl+K) and the ? overlay are two views over one command
registry. This probe checks what pytest cannot: that the real window shows
both, that every palette row carries the chord it claims, and that the map
lists exactly the same chords.

Run: python tools/probes/probe_shortcut_map.py
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from _common import Report, boot, save_artifact

if TYPE_CHECKING:
    from ui.command_palette import CommandPalette, ShortcutOverlay


def check_map_group_titles(overlay: ShortcutOverlay, report: Report) -> None:
    """Give the ? map's group titles the StateMD step the palette uses (dv-m8un).

    The map's group titles (Application, This dataset, ...) used to set a
    FieldMD object name with no rule in the app sheet, so they rendered with
    default QLabel styling — off the type scale. They now wear StateMD, the
    same muted 12px semibold tracked heading the palette's own group headings
    use (dv-6mzn), so both views label their groups identically.
    """
    from PySide6.QtWidgets import QLabel as _QLabel

    from ui import theme as _theme

    titles = [
        label
        for label in overlay.findChildren(_QLabel)
        if label.objectName() == "StateMD" and label.text()
    ]
    if not titles:
        report.check(False, "the ? map has StateMD group titles")
        return
    small = _theme.FONT_SMALL
    off_scale = [label.text() for label in titles if label.fontInfo().pixelSize() != small]
    report.check(
        not off_scale,
        "the ? map's group titles sit on the type scale",
        ", ".join(off_scale[:4]),
    )


def check_heading_ink(palette: CommandPalette, report: Report) -> None:
    """Group headings are theme-role ink on a real palette, not a fixed grey.

    Each heading row hosts a StateMD label painted from the theme palette,
    and that ink clears the 4.5:1 contract against the list surface on the
    active theme (dv-6mzn). A baked darkGray brush (~2.5:1 on the dark
    surface) failed the contract.
    """
    from PySide6.QtGui import QPalette as _QPalette
    from PySide6.QtWidgets import QLabel as _QLabel

    from ui import theme as _theme

    heading_failures: list[str] = []
    for row, command in enumerate(palette._rows):
        if command is not None:
            continue
        item = palette._list.item(row)
        widget = palette._list.itemWidget(item)
        if not isinstance(widget, _QLabel) or widget.objectName() != "StateMD":
            heading_failures.append(f"row {row}: not a StateMD heading")
            continue
        ink = widget.palette().color(_QPalette.ColorRole.WindowText).name().lower()
        surface = _theme.role("SURFACE_CARD")
        ratio = _theme.contrast_ratio(ink, surface)
        if ratio < 4.5:
            heading_failures.append(f"{widget.text()}: {ratio:.2f}:1")
    report.check(
        not heading_failures,
        "group headings carry theme ink that clears the contrast contract",
        ", ".join(heading_failures[:4]),
    )


def main() -> int:
    app, cfg = boot()
    from PySide6.QtWidgets import QLabel

    from ui.command_palette import build_command_palette, build_shortcut_overlay
    from ui.main_window import MainWindow

    report = Report("command palette and shortcut map")
    window = MainWindow(cfg)
    window.show()
    for _ in range(10):
        app.processEvents()

    registry = window.command_registry()
    report.check(
        len(registry) >= 6, "the registry holds the app commands", f"{len(registry)} commands"
    )
    report.check(
        registry.duplicate_shortcuts() == {},
        "no chord is claimed twice",
        "" if not registry.duplicate_shortcuts() else str(registry.duplicate_shortcuts()),
    )

    # -- the palette -------------------------------------------------------
    palette = build_command_palette(registry, window)
    palette.show()
    for _ in range(6):
        app.processEvents()
    report.check(palette.isVisible(), "the palette opens")
    save_artifact(palette, "command_palette.png")

    rows = [command for command in palette._rows if command is not None]
    report.check(bool(rows), "the palette lists commands", f"{len(rows)} rows")
    chords = {command.shortcut for command in rows if command.shortcut}
    report.check(bool(chords), "the rows show their chords", f"{len(chords)} chords")

    # Group headings are theme-role ink on a real palette (dv-6mzn).
    check_heading_ink(palette, report)

    # Every visible row shows the words and the chord of its command.
    mismatched: list[str] = []
    for row, command in enumerate(palette._rows):
        if command is None:
            continue
        widget = palette._list.itemWidget(palette._list.item(row))
        labels = [label.text() for label in widget.findChildren(QLabel)]
        if not labels or labels[0] != command.label:
            mismatched.append(f"{command.id}: label")
        elif command.shortcut and (len(labels) < 2 or labels[1] != command.shortcut):
            mismatched.append(f"{command.id}: chord")
    report.check(
        not mismatched, "every row shows its own label and chord", ", ".join(mismatched[:4])
    )

    # Filtering narrows to the matching commands.
    palette._search.setText("settings")
    filtered = [command for command in palette._rows if command is not None]
    report.check(
        all("settings" in command.searchable() for command in filtered) and filtered,
        "the search filters the list",
        f"{len(filtered)} row(s)",
    )
    palette._search.setText("zzzz-no-such-command")
    report.check(
        not [command for command in palette._rows if command is not None],
        "a query with no match leaves an empty list",
    )
    palette._search.setText("")
    palette.close()
    for _ in range(4):
        app.processEvents()

    # A command whose handler raises must not be a silent no-op: it is logged
    # and shown, and the palette stays open so the curator can retry or press
    # Esc (dv-8eh9). The modal dialog is stubbed - the probe runs headless
    # and the point is the palette, not the dialog itself.
    from ui.commands import Command, CommandRegistry

    def _fail() -> None:
        raise RuntimeError("probe-injected failure")

    shown: list[str] = []
    fail_registry = CommandRegistry()
    fail_registry.add(Command("cmd.probe.fail", "Failing probe", "Application", _fail))
    fail_palette = build_command_palette(fail_registry, window)
    fail_palette.show()
    for _ in range(4):
        app.processEvents()
    import ui.dialogs as _dialogs

    real_show_critical = _dialogs.show_critical
    _dialogs.show_critical = lambda parent, title, text, details="", retry=None: shown.append(title)
    try:
        fail_palette._activate_current()
    finally:
        _dialogs.show_critical = real_show_critical
    report.check(
        fail_palette.isVisible(),
        "a failing command leaves the palette open",
    )
    report.check(
        bool(shown),
        "a failing command surfaces a critical dialog",
        f"title: {shown[0] if shown else '(none)'}",
    )
    fail_palette.close()

    # -- the shortcut map --------------------------------------------------
    overlay = build_shortcut_overlay(registry, window)
    overlay.show()
    for _ in range(6):
        app.processEvents()
    report.check(overlay.isVisible(), "the ? map opens")
    save_artifact(overlay, "shortcut_map.png")
    check_map_group_titles(overlay, report)
    labels = [label.text() for label in overlay.findChildren(QLabel)]
    missing = [
        command.id
        for command in registry.commands
        if command.shortcut and (command.shortcut not in labels or command.label not in labels)
    ]
    report.check(not missing, "the map lists the palette's chords", ", ".join(missing[:4]))

    # The two views agree: same registry, same chords.
    map_chords = {command.shortcut for command in registry.commands if command.shortcut}
    report.check(map_chords == chords, "the map and the palette show the same chords")

    overlay.close()
    window.close()
    for _ in range(4):
        app.processEvents()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
