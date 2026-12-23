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
    from ui.main_window import MainWindow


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


def _footer_join_failures(footer, report, theme_name: str) -> list[str]:
    """Return straight-line violations of a dialog footer band (dv-p61j).

    The retest saw corner radii where the sections meet: rounded corners
    left the surface fill peeking through at the joins, and a rounded
    hairline would break the straight horizontal separator. The band's top
    corners stay square and its top hairline runs edge to edge, checked as
    painted pixels. Its bottom corners ride the surface's own RADIUS_XL
    (dv-ia96); a standalone child grab does not reproduce QSS radius
    clipping, so the rounded bottom edge is asserted end to end on the
    composite dialog render by ``_bottom_corner_failures``.
    """
    from ui import theme as _theme

    failures: list[str] = []
    edge = _theme.role("DIALOG_BORDER", theme_name).lower()
    img = footer.grab().toImage()
    w, h = footer.width(), footer.height()
    if w < 6 or h < 3:
        failures.append(f"footer too small to sample ({w}x{h})")
        return failures
    hairline = img.pixelColor(w // 2, 0).name().lower()
    left_sq = img.pixelColor(2, 0).name().lower()
    right_sq = img.pixelColor(w - 3, 0).name().lower()
    if not (left_sq == right_sq == hairline == edge):
        failures.append(f"hairline not straight ({left_sq}/{hairline}/{right_sq})")
    return failures


def _bottom_corner_failures(dialog, report: Report, theme_name: str) -> list[str]:
    """Assert the overlays close their bottom-outer corners with the surface (dv-ia96).

    The footer bands used to paint their bottom corners square, and because
    QSS does not clip a child widget to its parent's corner radius, that
    square DIALOG_FOOTER fill painted over the DialogSurface's rounded XL
    corners — the Ctrl+K card and the ? map read square at the bottom while
    every modal kept its rounded corners. The footer now carries the
    surface's own RADIUS_XL, so its curve coincides with the surface's. Grab
    the whole dialog (children included) and assert the painted pixels just
    inside the surface's bottom-outer corners: the square footer painted
    them DIALOG_FOOTER, the rounded card leaves them as the translucent
    stage; the middle of the bottom band is still footer fill. The
    composite is the only faithful sample: a standalone grab of the footer
    band does not apply the QSS radius clip, so it cannot prove the corner
    is cut.
    """
    from PySide6.QtCore import QPoint

    from ui import theme as _theme

    failures: list[str] = []
    foot = _theme.role("DIALOG_FOOTER", theme_name).lower()
    fill = _theme.role("DIALOG_SURFACE", theme_name).lower()
    surface = dialog.surface
    img = dialog.grab().toImage()
    w, h = surface.width(), surface.height()
    if w < 6 or h < 6:
        return [f"surface too small to sample ({w}x{h})"]
    corners = (
        ("bottom-left outer corner", QPoint(2, h - 1)),
        ("bottom-right outer corner", QPoint(w - 3, h - 1)),
    )
    for name, point in corners:
        pos = surface.mapTo(dialog, point)
        px = img.pixelColor(pos.x(), pos.y())
        if px.name().lower() in (foot, fill):
            failures.append(f"{name} paints {px.name()} (square bottom, not the surface's curve)")
    mid_pos = surface.mapTo(dialog, QPoint(w // 2, h - 2))
    mid = img.pixelColor(mid_pos.x(), mid_pos.y())
    if mid.name().lower() != foot:
        failures.append(f"bottom band interior paints {mid.name()} not {foot}")
    return failures


def _check_close_mark(dialog, report, what: str) -> None:
    """Float the close mark 14px in from the surface's top-right corner (dv-p61j).

    The mark used to sit inside a 56px title gutter, which the retest
    called out. It is now parented to the surface and pinned by
    ``_place_overlay`` at ``(width - 28 - 14, 14)``, the same corner the
    modal shell uses, checked on the live window geometry.
    """
    failures: list[str] = []
    mark = getattr(dialog, "_close_mark", None)
    if mark is None:
        failures.append("no close mark")
    else:
        surface = dialog.surface
        if mark.parent() is not surface:
            failures.append("mark not parented to the surface")
        x, y = mark.geometry().x(), mark.geometry().y()
        right = x + mark.geometry().width()
        if abs(right - (surface.width() - 14)) > 2:
            failures.append(f"right edge {right} not 14px in from {surface.width()}")
        if abs(y - 14) > 2:
            failures.append(f"top {y} not 14px")
        if not mark.isVisible():
            failures.append("mark not visible")
    report.check(
        not failures,
        f"{what} close mark floats on the surface's top-right corner",
        "; ".join(failures[:3]),
    )


def _check_search_below_header(palette: CommandPalette, report) -> None:
    """Keep the palette search in the body, below the header's bottom edge (dv-p61j).

    The search is parented to the body container, so its ``geometry()`` is
    body-relative; both are compared on the surface so the check holds
    regardless of who parents the search.
    """
    from PySide6.QtCore import QPoint as _QPoint

    failures: list[str] = []
    layout = palette.surface.layout()
    header = layout.itemAt(0).widget()
    search = palette._search
    if search.parent() is header:
        failures.append("search still lives in the header")
    search_top = search.mapTo(palette.surface, _QPoint(0, 0)).y()
    header_bottom = header.height() + header.mapTo(palette.surface, _QPoint(0, 0)).y()
    if search_top <= header_bottom:
        failures.append(f"search top {search_top} not below header bottom {header_bottom}")
    report.check(
        not failures,
        "the palette search sits in the body below the header",
        "; ".join(failures),
    )


def _check_footer_hint_one_line(dialog, report, what: str) -> None:
    """Keep the footer hint a wrap=False caption that paints on one line (dv-p61j)."""
    failures: list[str] = []
    hint = getattr(dialog, "_hint", None)
    if hint is None:
        item = dialog._footer.layout().itemAt(0)
        hint = item.widget()
    if hint is None:
        failures.append("no footer hint label")
    else:
        if hint.wordWrap():
            failures.append("hint may wrap (wrap=True)")
        line = hint.fontMetrics().height()
        if hint.height() > line + 4:
            failures.append(f"hint height {hint.height()} exceeds one line {line}")
    report.check(
        not failures,
        f"{what} footer hint stays on one line",
        "; ".join(failures),
    )


def _check_shortcut_grid_alignment(overlay: ShortcutOverlay, report, what: str) -> None:
    """Pad the ? grid body and align headings/labels left, chords right (dv-p61j).

    Scoped to the grid host widget: the overlay also owns a footer hint
    that wears the CaptionSM object name, and searching the whole overlay
    would read that outside-the-grid label as a misaligned chord.
    """
    from PySide6.QtWidgets import QLabel as _QLabel

    failures: list[str] = []
    body = overlay.surface.layout().itemAt(1).widget()
    grid_host = None
    if body is not None and body.layout() is not None:
        margins = body.layout().getContentsMargins()
        if tuple(margins) != (24, 14, 24, 20):
            failures.append(f"grid body padding {margins}")
        for i in range(body.layout().count()):
            widget = body.layout().itemAt(i).widget()
            if widget is not None and widget is not getattr(overlay, "_search", None):
                grid_host = widget
                break
    if grid_host is None:
        failures.append("no grid host in the body")
    else:
        labels = [w for w in grid_host.findChildren(_QLabel) if w.objectName() == "BodySM"]
        headings = [w for w in grid_host.findChildren(_QLabel) if w.objectName() == "StateMD"]
        chords = [w for w in grid_host.findChildren(_QLabel) if w.objectName() == "CaptionSM"]
        if not labels or not headings or not chords:
            failures.append("grid rows not rendered")
        else:
            if len({label.x() for label in labels}) != 1:
                failures.append("labels do not share a left edge")
            if {heading.x() for heading in headings} != {labels[0].x()}:
                failures.append("headings do not align with the labels")
            widest = max(label.x() + label.width() for label in labels)
            if not all(chord.x() > widest for chord in chords):
                failures.append("chords do not sit right of the labels")
            if len({chord.x() + chord.width() for chord in chords}) != 1:
                failures.append("chords are not right-aligned")
    report.check(
        not failures,
        f"{what} grid pads and aligns headings/labels left, chords right",
        "; ".join(failures[:4]),
    )


def check_palette_chrome(palette: CommandPalette, report: Report, theme_name: str) -> None:
    """Check the palette wears the shared dialog chrome, with no scrim (dv-4w4g).

    The card is the kit's ``DialogSurface``/``DialogFooter`` on
    DIALOG_SURFACE/DIALOG_BORDER/DIALOG_FOOTER read per theme, so a live
    switch repaints the card in place; the top hairline and the footer
    band are checked as painted pixels, not just as stylesheet text. A
    leftover ``DialogOverlay`` would mean a modal dim over the app, which
    the non-modal palette must never have. The footer's straight joins
    and the palette list's flush (borderless, 0px) face are checked here
    too (dv-p61j).
    """
    from PySide6.QtWidgets import QFrame as _QFrame

    from ui import theme as _theme

    surface = palette.findChild(_QFrame, "DialogSurface")
    footer = palette.findChild(_QFrame, "DialogFooter")
    failures: list[str] = []
    if surface is None:
        failures.append("no DialogSurface card")
    else:
        sheet = surface.styleSheet().lower()
        fill = _theme.role("DIALOG_SURFACE", theme_name).lower()
        edge = _theme.role("DIALOG_BORDER", theme_name).lower()
        if fill not in sheet:
            failures.append(f"surface fill {fill} missing")
        if edge not in sheet:
            failures.append(f"hairline {edge} missing")
        img = surface.grab().toImage()
        top = img.pixelColor(surface.width() // 2, 0).name().lower()
        if top != edge:
            failures.append(f"top hairline paints {top} not {edge}")
    if footer is None:
        failures.append("no dialog footer band")
    else:
        foot = _theme.role("DIALOG_FOOTER", theme_name).lower()
        img = footer.grab().toImage()
        mid = img.pixelColor(footer.width() // 2, footer.height() // 2).name().lower()
        if mid != foot:
            failures.append(f"footer paints {mid} not {foot}")
        failures.extend(_footer_join_failures(footer, report, theme_name))
        failures.extend(_bottom_corner_failures(palette, report, theme_name))
    # The palette list is flush: borderless and 0px corners, so the body
    # reads as straight full-width separators between header and footer
    # (dv-p61j). A framed rounded box would paint its 1px border at the
    # right edge here.
    list_img = palette._list.grab().toImage()
    list_mid = list_img.pixelColor(palette._list.width() - 1, palette._list.height() // 2)
    card = _theme.role("SURFACE_CARD", theme_name).lower()
    if list_mid.name().lower() != card:
        failures.append(f"list right edge paints {list_mid.name()} not {card} (a frame)")
    if palette.findChild(_QFrame, "DialogOverlay") is not None:
        failures.append("a DialogOverlay scrim dims the app behind the palette")
    report.check(
        not failures,
        f"the palette wears the dialog chrome ({theme_name})",
        ", ".join(failures[:4]),
    )


def _check_selection_band(palette, app, report, theme_name: str) -> None:
    """Paint the selected palette row with the per-theme fill, not the shared blue (dv-zw5x).

    The highlight used to fall back to the shared item-view selection —
    ACCENT_SECONDARY in both themes — through the QPalette: a strong blue
    that reads too dark under the black row ink in light mode, and a band
    louder than the dashboard table's hover in dark mode. The palette
    list's own sheet now paints pale ACCENT_SECONDARY on light and
    SURFACE_SUBTLE on dark. This reads the real row pixels — a stylesheet
    alone could be dead — and asserts the band is this theme's fill, not
    the other theme's.
    """
    from PySide6.QtGui import QColor

    from ui import theme as _theme

    list_widget = palette._list
    row = next(
        (i for i, command in enumerate(palette._rows) if command is not None),
        0,
    )
    item = list_widget.item(row)
    item.setSelected(True)
    list_widget.setCurrentItem(item)
    _pump(app, 8)

    fill = QColor(
        _theme.role("SURFACE_SUBTLE" if theme_name == "dark" else "ACCENT_SECONDARY", theme_name)
    )
    other = QColor(
        _theme.role("ACCENT_SECONDARY" if theme_name == "dark" else "SURFACE_SUBTLE", theme_name)
    )
    report.check(fill != other, f"the {theme_name} band differs from the other theme's fill")

    img = list_widget.grab().toImage()
    rect = list_widget.visualItemRect(item)
    y = rect.center().y()
    hits = total = 0
    for x in range(rect.left() + rect.width() // 4, rect.right() - rect.width() // 4, 2):
        total += 1
        if img.pixelColor(x, y) == fill:
            hits += 1
    report.check(
        hits >= total // 2,
        f"the selected row paints the {theme_name} band ({fill.name()})",
        f"{hits}/{total} band pixels",
    )


def _pump(app, rounds: int = 8) -> None:
    for _ in range(rounds):
        app.processEvents()


def _check_row_labels(palette, report) -> None:
    """Verify every visible palette row shows its command's label and chord."""
    from PySide6.QtWidgets import QLabel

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


def _check_bound_window_chords(window, app, report) -> None:
    """Verify the window binds the advertised chords (dv-efdz).

    The map promises "?" and "Ctrl+K"; the window must bind both as
    WindowShortcuts so they reach the shortcut runner from any focused
    child - a type-ahead list or a table - instead of relying on a key
    bubbling to MainWindow.keyPressEvent (which a list swallows). Text
    fields still keep the key through Qt's ShortcutOverride.
    """
    from PySide6.QtCore import Qt as _Qt

    bound = {s.key().toString(): s for s in window._shortcuts}
    for chord in ("?", "Ctrl+K", "Ctrl+,", "Ctrl+L", "Alt+Left"):
        report.check(chord in bound, f"the window binds {chord}")
        if chord in bound:
            report.check(
                bound[chord].context() == _Qt.ShortcutContext.WindowShortcut,
                f"{chord} is a WindowShortcut",
            )
    q_entry = bound.get("?")
    if q_entry is not None:
        q_entry.activated.emit()
        _pump(app, 6)
        report.check(
            window._shortcuts_overlay is not None and window._shortcuts_overlay.isVisible(),
            "pressing ? opens the shortcut map",
        )
        if window._shortcuts_overlay is not None:
            _check_overlay_drawn(
                window._shortcuts_overlay, window, report, "the ? map", min_height=150
            )
            window._shortcuts_overlay.close()
        _pump(app)
    k_entry = bound.get("Ctrl+K")
    if k_entry is not None:
        k_entry.activated.emit()
        _pump(app, 6)
        report.check(
            getattr(window, "_palette", None) is not None and window._palette.isVisible(),
            "pressing Ctrl+K opens the palette",
        )
        if getattr(window, "_palette", None) is not None:
            _check_overlay_drawn(window._palette, window, report, "the palette", min_height=220)
            window._palette.close()
        _pump(app)


def _check_overlay_drawn(
    dialog: CommandPalette | ShortcutOverlay,
    window: MainWindow,
    report: Report,
    what: str,
    *,
    min_height: int,
) -> None:
    """Assert the overlay draws full-size, centred on its parent window (dv-wjfr).

    The regression: the re-skin built the shared DialogSurface but never
    added it to the dialog's layout, so both overlays opened zero-height —
    the chord fired, the main window lost focus, and nothing was drawn.
    Every geometry assertion here is window-relative, never screen-fixed:
    the surface must be a real, legible card wholly inside and centred on
    the app window that opened it, with only the elevation shadow clearing
    around it.
    """
    from PySide6.QtCore import QRect

    win_rect = window.geometry()
    geo = dialog.geometry()
    surface = dialog.surface.geometry()
    surface_rect = QRect(geo.topLeft() + surface.topLeft(), surface.size())

    failures: list[str] = []
    if dialog.height() < min_height:
        failures.append(f"dialog height {dialog.height()} < {min_height}")
    if surface.height() < 150:
        failures.append(f"surface height {surface.height()} < 150")
    if surface.width() < 400:
        failures.append(f"surface width {surface.width()} < 400")
    if not win_rect.contains(surface_rect):
        failures.append(f"surface {surface_rect} escapes window {win_rect}")
    dx = surface_rect.x() - win_rect.x() - (win_rect.width() - surface_rect.width()) // 2
    dy = surface_rect.y() - win_rect.y() - (win_rect.height() - surface_rect.height()) // 2
    if abs(dx) > 3 or abs(dy) > 3:
        failures.append(f"surface off-centre by ({dx}, {dy})")
    report.check(
        not failures, f"{what} draws real and centred on the window", "; ".join(failures[:4])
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
    # How many top-level windows the app owns with nothing open; after the
    # palette and map are closed it must be back to this (dv-4w4g).
    baseline_windows = len(app.topLevelWidgets())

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
    _check_overlay_drawn(palette, window, report, "the palette", min_height=220)
    save_artifact(palette, "command_palette.png")

    rows = [command for command in palette._rows if command is not None]
    report.check(bool(rows), "the palette lists commands", f"{len(rows)} rows")
    chords = {command.shortcut for command in rows if command.shortcut}
    report.check(bool(chords), "the rows show their chords", f"{len(chords)} chords")

    # The palette wears the shared dialog chrome, repainted in place by a
    # live theme switch, with no modal scrim behind it (dv-4w4g).
    from ui import theme as _theme

    _pump(app, 4)
    check_palette_chrome(palette, report, "light")
    _check_selection_band(palette, app, report, "light")
    _theme.set_active_theme("dark")
    _theme.apply_theme(app, "dark", retheme=True)
    _pump(app, 8)
    check_palette_chrome(palette, report, "dark")
    _check_selection_band(palette, app, report, "dark")
    _theme.set_active_theme("light")
    _theme.apply_theme(app, "light", retheme=True)
    _pump(app, 8)
    check_palette_chrome(palette, report, "light")

    # The p61j re-draw: close mark floats top-right on the surface, the
    # search lives in the body below the header, and the footer hint stays
    # on one line.
    _check_close_mark(palette, report, "the palette")
    _check_search_below_header(palette, report)
    _check_footer_hint_one_line(palette, report, "the palette")

    # Group headings are theme-role ink on a real palette (dv-6mzn).
    check_heading_ink(palette, report)

    # Every visible row shows the words and the chord of its command.
    _check_row_labels(palette, report)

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
    _check_overlay_drawn(overlay, window, report, "the ? map", min_height=150)
    save_artifact(overlay, "shortcut_map.png")
    check_map_group_titles(overlay, report)

    # The p61j/ia96 re-draw of the ? map: same close-mark corner, straight
    # footer joins, one-line hint, and the padded right-aligned grid — with
    # the footer's bottom corners closing the surface's rounded edge in
    # both themes (dv-ia96).
    from PySide6.QtWidgets import QFrame as _QFrame

    for _theme_name in ("light", "dark"):
        _theme.set_active_theme(_theme_name)
        _theme.apply_theme(app, _theme_name, retheme=True)
        _pump(app, 8)
        ov_footer = overlay.findChild(_QFrame, "DialogFooter")
        if ov_footer is None:
            report.check(False, "the ? map has a DialogFooter band (dv-p61j)")
            continue
        join_failures = [
            *_footer_join_failures(ov_footer, report, _theme_name),
            *_bottom_corner_failures(overlay, report, _theme_name),
        ]
        report.check(
            not join_failures,
            f"the ? map footer joins stay straight and its bottom corners close ({_theme_name})",
            "; ".join(join_failures[:3]),
        )
    _check_close_mark(overlay, report, "the ? map")
    _check_footer_hint_one_line(overlay, report, "the ? map")
    _check_shortcut_grid_alignment(overlay, report, "the ? map")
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
    for _ in range(4):
        app.processEvents()

    # -- the window really binds the advertised chords (dv-efdz) -----------
    _check_bound_window_chords(window, app, report)

    window.close()
    for _ in range(6):
        app.processEvents()
    # A closed palette or overlay must not linger as a top-level window:
    # WA_DeleteOnClose plus the window's singleton guard drops them
    # before the next open builds a fresh one (dv-4w4g).
    remaining = len(app.topLevelWidgets())
    report.check(
        remaining == baseline_windows,
        "no palette or map widget leaks behind after close",
        f"{remaining} top-level widgets",
    )
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
