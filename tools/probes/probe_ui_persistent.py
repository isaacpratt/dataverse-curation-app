"""Probe: the seven persistent UI reports (2026-12-12), measured.

Items 1/2/4/5/7 asserted with numbers (a text-only reader cannot use a
screenshot): toggle parent/size/click, tab-bar floor + painted gaps,
rail == top-bar width, table first-column ink inset, and scrollbar
lane colours rendered in both themes.

Run: python tools/probes/probe_ui_persistent.py
"""

from __future__ import annotations

import sys
from collections import Counter

from _common import Report, boot


def _grab(widget):
    from PySide6.QtGui import QPixmap

    pm = QPixmap(max(1, widget.width()), max(1, widget.height()))
    widget.render(pm)
    return pm.toImage()


def _lum(color) -> float:
    return 0.2126 * color.red() + 0.7152 * color.green() + 0.0722 * color.blue()


def _ink_minx(img, y0: int, y1: int) -> int | None:
    """First ink column in a band, ink = well below the band's right-edge bg."""
    minx = None
    for y in range(max(0, y0), min(img.height(), y1)):
        bg = _lum(img.pixelColor(img.width() - 3, y))
        for x in range(min(90, img.width())):
            if _lum(img.pixelColor(x, y)) < bg - 50:
                if minx is None or x < minx:
                    minx = x
                break
    return minx


def _pump(app, rounds: int = 5) -> None:
    for _ in range(rounds):
        app.processEvents()


def _check_toggle(app, view, report) -> None:
    """Item 1: sidebar toggle pinned in the rail band, both states."""
    from PySide6.QtCore import Qt

    btn = view._sidebar_toggle_btn
    for collapsed in (False, True):
        view._sidebar_user_collapsed = collapsed
        view._sync_sidebar()
        _pump(app)
        report.check(
            btn.parentWidget() is view._rail_toggle_host
            and view._side_tabs.cornerWidget(Qt.Corner.TopRightCorner) is None,
            f"toggle parent is the rail host (collapsed={collapsed})",
            f"parent={btn.parentWidget().objectName() if btn.parentWidget() else None}",
        )
        report.check(
            (btn.width(), btn.height()) == (32, 32) and btn.isVisible(),
            f"toggle is a visible fixed 32px button (collapsed={collapsed})",
            f"size={btn.width()}x{btn.height()} visible={btn.isVisible()}",
        )
    view._sidebar_user_collapsed = False
    view._sync_sidebar()
    btn.click()
    _pump(app)
    report.check(view._sidebar_collapsed is True, "toggle click collapses the sidebar")
    btn.click()
    _pump(app)
    report.check(view._sidebar_collapsed is False, "toggle click expands the sidebar")


def _check_tab_header(view, report) -> None:
    """Item 2: tab-bar floor (48px, uncapped) + painted gaps between faces."""
    from ui import theme

    tab_bar = view._side_tabs.tabBar()
    report.check(
        tab_bar.height() >= 48 and tab_bar.height() >= tab_bar.sizeHint().height(),
        "tab bar height is at least the 48px floor and its size hint",
        f"h={tab_bar.height()} hint={tab_bar.sizeHint().height()}",
    )
    report.check(
        tab_bar.maximumHeight() > tab_bar.sizeHint().height(),
        "tab bar has no height cap (floor, not fixed)",
        f"max={tab_bar.maximumHeight()}",
    )
    img = _grab(tab_bar)
    border = theme.role("BORDER_CONTROL", "light").lower()
    # Mid-face scan row (y=24: faces span ~7..39; corners antialias).
    y = 24
    edges = [x for x in range(img.width()) if img.pixelColor(x, y).name().lower() == border]
    # Cluster consecutive border pixels (each face edge is ~1-2px wide):
    # three faces give six edges; neighbours' facing edges sit a margin apart.
    clusters: list[list[int]] = []
    for x in edges:
        if clusters and x - clusters[-1][-1] <= 2:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    centres = [sum(c) // len(c) for c in clusters]
    face_gaps = [centres[i + 2] - centres[i + 1] - 1 for i in range(0, len(centres) - 2, 2)]
    report.check(
        len(centres) == 6 and all(g >= 4 for g in face_gaps),
        "painted tab faces keep gaps between neighbours",
        f"edge centres={centres} face gaps={face_gaps}",
    )


def _check_rail(app, view, report) -> None:
    """Item 4: rail band == top-bar width, both fold states."""
    top = view._rail.parentWidget()
    for collapsed in (False, True):
        view._sidebar_user_collapsed = collapsed
        view._sync_sidebar()
        _pump(app)
        report.check(
            view._rail.width() == top.width(),
            f"rail spans the full top-bar width (collapsed={collapsed})",
            f"rail={view._rail.width()} top={top.width()}",
        )
    view._sidebar_user_collapsed = False
    view._sync_sidebar()


def _check_tables(app, report) -> None:
    """Item 5: first-column ink inset on both table classes."""
    from PySide6.QtWidgets import QTableWidgetItem

    from ui.queue_table import VirtualQueueTable
    from ui.widgets import AppTable, set_flush_table_style

    vt = VirtualQueueTable(
        [("a", "AlphaTitle", True), ("b", "Beta", True)],
        widths={0: 220, 1: 120},
        text_fn=lambda r, k: "CellTextHere" if k == "a" else "x",
    )
    set_flush_table_style(vt)
    vt.set_rows([{"a": "CellTextHere", "b": "x"}])
    vt.resize(340, 220)
    vt.show()
    _pump(app, 8)
    vimg = _grab(vt)
    row_ink = _ink_minx(vimg, 45, 75)
    report.check(
        row_ink is not None and row_ink >= 10,
        "virtual queue first-column cells are inset from the left edge",
        f"ink x={row_ink}",
    )
    hdr_ink = _ink_minx(vimg, 2, 24)
    report.check(
        hdr_ink is not None and hdr_ink >= 10,
        "virtual queue header labels are inset from the left edge",
        f"ink x={hdr_ink}",
    )
    at = AppTable(["AlphaTitle", "Beta"])
    set_flush_table_style(at)
    at.setRowCount(2)
    for i in range(2):
        at.setItem(i, 0, QTableWidgetItem("CellTextHere"))
        at.setItem(i, 1, QTableWidgetItem("x"))
    at.resize(340, 220)
    at.show()
    _pump(app, 8)
    aimg = _grab(at)
    a_row = _ink_minx(aimg, 45, 75)
    a_hdr = _ink_minx(aimg, 2, 24)
    report.check(
        a_row is not None and a_row >= 10, "AppTable first-column cells are inset", f"ink x={a_row}"
    )
    report.check(
        a_hdr is not None and a_hdr >= 10, "AppTable header labels are inset", f"ink x={a_hdr}"
    )


def _check_lanes(app, view, report) -> None:
    """Item 7: lane colours follow their surfaces, both themes."""
    from PySide6.QtCore import Qt

    from ui import theme

    side = view._side_scroll
    side.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
    for name in ("light", "dark"):
        theme.set_active_theme(name)
        theme.apply_theme(app, name, retheme=True)
        _pump(app, 6)
        page_hex = theme.role("SURFACE_PAGE", name).lower()
        card_hex = theme.role("SURFACE_CARD", name).lower()
        report.check(
            page_hex in view._scroll.styleSheet().lower(),
            f"main lane sheet is the page colour ({name})",
            view._scroll.styleSheet()[:90],
        )
        report.check(
            card_hex in side.styleSheet().lower() and page_hex not in side.styleSheet().lower(),
            f"sidebar lane sheet is the card colour ({name})",
            side.styleSheet()[:90],
        )
        # Rendered: force the sidebar bar visible and compare lane vs card.
        side.setMinimumHeight(10)
        view.resize(1400, 300)
        _pump(app, 8)
        simg = _grab(side)
        if simg.width() > 30 and side.verticalScrollBar().isVisible():
            # The handle travels the lane column; the lane colour is the
            # column's non-handle colour, sampled beside the card surface.
            lane_col = Counter(
                simg.pixelColor(simg.width() - 4, yy).name().lower()
                for yy in range(0, simg.height(), 3)
            )
            surf_col = Counter(
                simg.pixelColor(simg.width() - 16, yy).name().lower()
                for yy in range(0, simg.height(), 3)
            )
            surf_bg = surf_col.most_common(1)[0][0]
            report.check(
                card_hex in lane_col and surf_bg == card_hex,
                f"sidebar lane renders as the card surface ({name})",
                f"lane colours={lane_col.most_common(3)} surf={surf_bg} card={card_hex}",
            )
        else:
            report.check(False, f"sidebar bar visible to sample ({name})", "bar hidden")
        view.resize(1400, 800)
        _pump(app)
    side.setMinimumHeight(0)
    side.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    theme.set_active_theme("light")
    theme.apply_theme(app, "light", retheme=True)


def main() -> int:
    app, cfg = boot()
    from ui.dataset import DatasetDetailView

    report = Report("persistent UI reports")
    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/PERSISTENT",
        "Persistent probe",
        cached_metadata={"id": 1},
        cached_inventory=[],
    )
    view.resize(1400, 800)
    view.show()
    _pump(app, 10)

    _check_toggle(app, view, report)
    _check_tab_header(view, report)
    _check_rail(app, view, report)
    _check_tables(app, report)
    _check_lanes(app, view, report)

    view.close()
    app.processEvents()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
