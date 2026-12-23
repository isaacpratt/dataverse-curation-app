"""Probe: the dialog shell's geometry matches the approved mockup (dv-hb00).

Offscreen, against a throwaway workspace. Builds the shared AppDialog shell
both in its standard dismissible form and its high-stakes form, then asserts
the approved geometry: the surface is min(420/500/560, window - 40) wide and
centred on the app window, and the dim and stage cover exactly the app
window - not the screen (dv-srle). Each window sits at a known position away
from the screen's edge, so the checks can prove the dialog neither dims nor
centres on the screen. The close mark is a 28x28 button in the header's
top-right (hidden for high-stakes), and the footer band reads secondary
action, primary action, left-to-right, right-aligned in the band with the
hint on the left (dv-nix0).

This is the before/after instrument for the dialog-shell implementation; it
asserts geometry in-process because a saved PNG proves nothing by itself.

Run: python tools/probes/probe_dialog_shell.py
"""

from __future__ import annotations

import sys

from _common import Report, boot, save_artifact
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QLabel, QPushButton, QWidget


def _dialog(app, host: QWidget, *, high_stakes: bool = False, width: str = "standard"):
    """Open a dialog on the same screen as the trigger, and return it."""
    from ui.widgets import AppDialog

    title = "Delete permanently" if high_stakes else "Confirm start"
    desc = "This cannot be undone." if high_stakes else "The dataset is ready for its first review."
    dlg = AppDialog(
        host,
        title=title,
        desc=desc,
        high_stakes=high_stakes,
        width=width,
    )
    dlg.set_body(QLabel("Body copy the curator should read before deciding."))
    dlg.add_footer_action("Cancel", kind="secondary")
    if high_stakes:
        dlg.add_footer_action("Delete permanently", dangerous=True)
    else:
        dlg.add_footer_action("Start review", kind="primary", default=True)
    dlg.set_footer_hint("Runs exactly the shell a call site uses.")
    dlg.show()
    for _ in range(8):
        app.processEvents()
    return dlg


def main() -> int:
    app, _cfg = boot()
    from ui.widgets import AppDialog

    report = Report("dialog shell geometry")

    # One surface at each defined width, over the same host window. The
    # window sits at a known position clear of the screen's edge, so the
    # dialog can only cover and centre on the window (dv-srle).
    widths = AppDialog.SIZES
    avail = app.primaryScreen().availableGeometry()
    win_size = QSize(min(1100, avail.width() - 260), min(760, avail.height() - 200))
    for name, expected in widths.items():
        host = QWidget()
        host.setGeometry(avail.x() + 120, avail.y() + 80, win_size.width(), win_size.height())
        host.show()
        app.processEvents()
        window_rect = host.geometry()
        dlg = _dialog(app, host, width=name)

        # The stage spans exactly the app window, not the screen.
        report.check(
            dlg.geometry() == window_rect,
            f"the {name} dialog stage spans the app window",
            f"stage={dlg.geometry()} window={window_rect}",
        )
        report.check(
            dlg.scrim.geometry() == QRect(0, 0, window_rect.width(), window_rect.height()),
            f"the {name} dim covers the app window, not the screen",
            f"scrim={dlg.scrim.geometry()} window={window_rect.size()}",
        )
        outside = QPoint(window_rect.x() - 1, window_rect.y() - 1)
        report.check(
            not dlg.geometry().contains(outside),
            f"the {name} dim stops at the window edge",
            f"window@{window_rect.topLeft()} dim={dlg.geometry()}",
        )

        wanted = min(expected, window_rect.width() - 40)
        report.check(
            dlg.surface.width() == wanted,
            f"the {name} surface is min({expected}, window - 40) wide",
            f"surface={dlg.surface.width()} wanted={wanted}",
        )
        centre = dlg.surface.geometry().center()
        report.check(
            abs(centre.x() - window_rect.width() // 2) <= 1
            and abs(centre.y() - window_rect.height() // 2) <= 1,
            f"the {name} surface is centred on the app window",
            f"centre={centre} window=({window_rect.width() // 2}, {window_rect.height() // 2})",
        )
        report.check(
            dlg.scrim.rect().contains(dlg.surface.geometry().center()),
            f"the {name} surface sits inside the dim",
            f"scrim={dlg.scrim.geometry()}, surface={dlg.surface.geometry()}",
        )

        # Body is a scrolling window; a fixed 500px surface at 800px-high
        # viewport leaves the body its natural height (content + 34).
        report.check(
            dlg.body.height() >= 1,
            f"the {name} body window is laid out",
            f"height={dlg.body.height()}",
        )
        mark = dlg.close_mark
        report.check(
            mark is not None and mark.width() == 28 and mark.height() == 28,
            f"the standard {name} dialog shows a 28x28 close mark",
            f"mark={None if mark is None else (mark.width(), mark.height())}",
        )
        if mark is not None:
            # right gutter 14 + mark 28 = 42 from the surface's right edge.
            report.check(
                dlg.surface.width() - (mark.x() + mark.width()) == 14,
                f"the close mark keeps its right margin on {name}",
                f"surface={dlg.surface.width()} mark_right={mark.x() + mark.width()}",
            )
            report.check(
                mark.y() == 14,
                f"the close mark sits 14px below the surface top on {name}",
                f"y={mark.y()}",
            )

        # The footer action order is call order, secondary then primary.
        names = [
            btn.objectName() for btn in dlg.footer.findChildren(QPushButton) if btn.isVisible()
        ]
        report.check(
            "SecondaryButton" in names and "PrimaryButton" in names,
            f"the {name} footer carries one secondary and one primary action",
            f"actions={names}",
        )
        hint = dlg._hint
        report.check(
            hint is not None and hint.isVisible(),
            f"the {name} footer shows the quiet hint on the left",
            f"hint={hint is not None}",
        )

        # The actions group at the footer's right edge: the primary hugs the
        # right margin, the secondary sits flush to its left, and the hint
        # stays on the far left (dv-nix0).
        buttons = {
            btn.objectName(): btn for btn in dlg.footer.findChildren(QPushButton) if btn.isVisible()
        }
        primary = buttons.get("PrimaryButton")
        secondary = buttons.get("SecondaryButton")
        if primary is not None and secondary is not None and hint is not None:
            gap = dlg.footer.width() - (primary.x() + primary.width())
            report.check(
                0 <= gap <= 16,
                f"the {name} primary action hugs the footer's right edge (dv-nix0)",
                f"footer={dlg.footer.width()} right_gap={gap}",
            )
            spacing = dlg._footer_layout.spacing()
            report.check(
                0 <= primary.x() - (secondary.x() + secondary.width()) <= spacing,
                f"the {name} secondary reads immediately left of the primary (dv-nix0)",
                f"secondary={secondary.x()}+{secondary.width()} primary={primary.x()} spacing={spacing}",
            )
            report.check(
                hint.x() < secondary.x(),
                f"the {name} hint keeps the left of the actions (dv-nix0)",
                f"hint_x={hint.x()} actions_x={secondary.x()}",
            )

        path = save_artifact(dlg, f"dialog_shell_{name}.png")
        print(f"  [note] screenshot: {path.name}")
        dlg.reject()
        dlg.deleteLater()
        app.processEvents()
        host.deleteLater()
        app.processEvents()

    # High-stakes hides the close mark and resists a backdrop click.
    host = QWidget()
    host.resize(1200, 800)
    host.show()
    app.processEvents()
    hs = _dialog(app, host, high_stakes=True)
    report.check(
        hs.close_mark is None,
        "the high-stakes dialog hides the close mark",
        "mark present" if hs.close_mark is not None else "mark hidden",
    )
    surface = hs.surface
    # A scrim point just outside the surface's top-left corner.
    point = surface.pos() - QPoint(2, 2) if surface.isVisible() else QPoint(2, 2)
    from PySide6.QtTest import QTest

    QTest.mouseClick(hs.scrim, Qt.MouseButton.LeftButton, pos=point)
    app.processEvents()
    report.check(
        hs.isVisible(),
        "a backdrop click does not dismiss a high-stakes dialog",
        f"visible={hs.isVisible()}",
    )
    path = save_artifact(hs, "dialog_shell_high_stakes.png")
    print(f"  [note] screenshot: {path.name}")
    hs.reject()
    hs.deleteLater()
    app.processEvents()
    host.deleteLater()
    app.processEvents()

    # The themed input prompts (ask_text / ask_multiline) wear the same
    # DIALOG_SURFACE sheet as any other dialog shell, in both themes (dv-exn7).
    # Each prompt runs its own exec loop; the timer grabs the running modal's
    # surface sheet, then rejects so the loop ends.
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication as QApp

    from ui import dialogs
    from ui.theme import apply_theme, role, set_active_theme

    def _prompt_surface(prompt, title: str, label: str) -> str:
        """Run a themed prompt to a painted surface and return its sheet."""
        seen: list[str] = []

        def _peek() -> None:
            dlg = QApp.activeModalWidget()
            if dlg is not None:
                seen.append(dlg.surface.styleSheet())
                dlg.reject()

        QTimer.singleShot(0, _peek)
        prompt(None, title, label)
        return seen[-1] if seen else ""

    set_active_theme("dark")
    apply_theme(app, "dark", retheme=True)
    dark_sheet = _prompt_surface(dialogs.ask_text, "Name this preset", "Preset name")
    report.check(
        role("DIALOG_SURFACE", "dark") in dark_sheet,
        "the themed text prompt wears DIALOG_SURFACE in dark",
        f"sheet={dark_sheet!r}",
    )
    dark_multi = _prompt_surface(dialogs.ask_multiline, "Disposition note", "Note")
    report.check(
        role("DIALOG_SURFACE", "dark") in dark_multi,
        "the themed multi-line prompt wears DIALOG_SURFACE in dark",
        f"sheet={dark_multi!r}",
    )
    set_active_theme("light")
    apply_theme(app, "light", retheme=True)
    light_sheet = _prompt_surface(dialogs.ask_text, "Name this preset", "Preset name")
    report.check(
        role("DIALOG_SURFACE", "light") in light_sheet,
        "the themed text prompt wears DIALOG_SURFACE in light",
        f"sheet={light_sheet!r}",
    )

    # The header and body read as one surface: both paint DIALOG_SURFACE in
    # light and dark, and only the footer band steps down to DIALOG_FOOTER
    # (dv-wvbd). This is pixel equality, not just sheet strings - the body
    # window used to pick up the app-wide ``QScrollArea`` page rule, so a
    # SURFACE_PAGE body sat against a DIALOG_SURFACE header and the join
    # showed a seam. Each check samples the grabbed surface: the header well
    # above the close mark, the body past its content, the footer band clear
    # of the hairline and both bottom corners. The dialog's static labels
    # (title, description, hint) are selectable in both themes too.
    for theme_name in ("light", "dark"):
        set_active_theme(theme_name)
        apply_theme(app, theme_name, retheme=True)
        host2 = QWidget()
        host2.resize(900, 600)
        host2.show()
        app.processEvents()
        dl = _dialog(app, host2)
        try:
            body_top = dl.body.mapTo(dl.surface, QPoint(0, 0)).y()
            img = dl.surface.grab().toImage()
            header_px = img.pixelColor(dl.surface.width() - 30, 5)
            body_px = img.pixelColor(dl.surface.width() - 30, body_top + 40)
            footer_px = img.pixelColor(dl.surface.width() - 30, dl.surface.height() - 12)
            surface_col = QColor(role("DIALOG_SURFACE", theme_name))
            footer_col = QColor(role("DIALOG_FOOTER", theme_name))
            report.check(
                header_px == surface_col,
                f"the {theme_name} header paints DIALOG_SURFACE",
                f"header={header_px.name()} expected={surface_col.name()}",
            )
            report.check(
                body_px == surface_col,
                f"the {theme_name} body paints DIALOG_SURFACE, not the page colour",
                f"body={body_px.name()} expected={surface_col.name()}",
            )
            report.check(
                body_px == header_px,
                f"the {theme_name} header/body join reads as one surface",
                f"header={header_px.name()} body={body_px.name()}",
            )
            report.check(
                footer_px == footer_col,
                f"the {theme_name} footer keeps DIALOG_FOOTER",
                f"footer={footer_px.name()} expected={footer_col.name()}",
            )
            for label, where in (
                (dl.title_label, "title"),
                (dl.desc_label, "description"),
                (dl._hint, "footer hint"),
            ):
                flags = label.textInteractionFlags()
                report.check(
                    bool(flags & Qt.TextInteractionFlag.TextSelectableByMouse),
                    f"the {theme_name} dialog {where} label is selectable",
                    f"flags={flags.value}",
                )
        finally:
            dl.reject()
            dl.deleteLater()
            app.processEvents()
            host2.deleteLater()
            app.processEvents()
    set_active_theme("light")
    apply_theme(app, "light", retheme=True)

    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
