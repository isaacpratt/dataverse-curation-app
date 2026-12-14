"""Probe: the seven persistent UI reports (2026-12-12), measured.

Items 1/2/4/5/7 asserted with numbers (a text-only reader cannot use a
screenshot): sidebar toggle placement (sidebar header band when open,
Dataset checks header when closed) at normal and 280px-minimum widths
plus Response-header parity numbers, tab-bar painted gaps, rail ==
top-bar width, table first-column ink inset, and scrollbar lane
colours rendered in both themes.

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
    """Item 1 (dv-j4z1): toggle placement, parity and the 280px minimum.

    Open, the one toggle sits in the sidebar header band beside the tab
    buttons; closed, it sits at the right end of the Dataset checks card
    header. Never in the rail.
    """
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QFrame

    btn = view._sidebar_toggle_btn
    band = view._sidebar_header_band
    tab_bar = view._side_tab_bar
    meta_top = view._meta_card.findChild(QFrame, "CardTopBar")
    resp_top = view._response_composer._sidebar_card.findChild(QFrame, "CardTopBar")
    report.check(
        not hasattr(view, "_rail_toggle_host") and not hasattr(view, "_side_tabs"),
        "the rail toggle host and the old tab widget are gone",
    )

    # Open: inside the sidebar header band, right of the tab buttons.
    view._sidebar_user_collapsed = False
    view._sync_sidebar()
    _pump(app)
    report.check(
        btn.parentWidget() is band and band.isAncestorOf(tab_bar) and band.isAncestorOf(btn),
        "open toggle sits in the sidebar header band beside the tabs",
        f"parent={btn.parentWidget().objectName() if btn.parentWidget() else None} "
        f"btn.x={btn.x()} tab_right={tab_bar.x() + tab_bar.width()}",
    )
    report.check(
        (btn.width(), btn.height()) == (32, 32) and btn.isVisible(),
        "open toggle is a visible fixed 32px button",
        f"size={btn.width()}x{btn.height()} visible={btn.isVisible()}",
    )

    # Parity with the Response sidebar header, as numbers.
    resp_btn = view._response_composer._recommendations_collapse_btn
    report.check(
        band.styleSheet() == resp_top.styleSheet(),
        "sidebar band sheet equals the Response sidebar band sheet",
        f"background in band sheet: {band.styleSheet()[:80]}",
    )
    report.check(
        band.layout().contentsMargins() == resp_top.layout().contentsMargins()
        and band.layout().spacing() == resp_top.layout().spacing(),
        "band margins/spacing equal the Response band",
        f"band={band.layout().contentsMargins()} spacing={band.layout().spacing()} "
        f"resp={resp_top.layout().contentsMargins()} spacing={resp_top.layout().spacing()}",
    )
    report.check(
        band.height() == resp_top.sizeHint().height() == band.sizeHint().height(),
        "band heights equal (painted dataset band vs response band hint)",
        f"band h={band.height()} hint={band.sizeHint().height()} "
        f"resp hint={resp_top.sizeHint().height()}",
    )
    report.check(
        (btn.width(), btn.height()) == (resp_btn.width(), resp_btn.height()) == (32, 32),
        "toggle button size equals the Response collapse button",
        f"dataset={btn.width()}x{btn.height()} response={resp_btn.width()}x{resp_btn.height()}",
    )

    # Round trip: band click folds into the Dataset checks header;
    # that placement's click reopens into the band.
    btn.click()
    _pump(app)
    report.check(
        view._sidebar_collapsed is True
        and btn.parentWidget() is meta_top
        and btn.isVisible()
        and meta_top.width() - (btn.x() + btn.width()) == 16,
        "closed toggle sits at the Dataset checks header's right end (16px inset)",
        f"collapsed={view._sidebar_collapsed} parent="
        f"{btn.parentWidget().objectName() if btn.parentWidget() else None} "
        f"inset={meta_top.width() - (btn.x() + btn.width())}",
    )
    btn.click()
    _pump(app)
    report.check(
        view._sidebar_collapsed is False and btn.parentWidget() is band and btn.isVisible(),
        "toggle click expands the sidebar back into its header band",
    )

    # Minimum width: 304px host = 280px sidebar + 12px air each side.
    view._side_host.setFixedWidth(304)
    _pump(app, 8)
    toggle_in_tabs = QRect(btn.x() - tab_bar.x(), btn.y() - tab_bar.y(), btn.width(), btn.height())
    overlaps = [i for i in range(tab_bar.count()) if tab_bar.tabRect(i).intersects(toggle_in_tabs)]
    report.check(
        view._side_scroll.width() == 280 and view._side_card.width() == 280,
        "sidebar sits at its 280px minimum",
        f"scroll={view._side_scroll.width()} card={view._side_card.width()}",
    )
    report.check(
        not overlaps
        and btn.isVisible()
        and band.width() - (btn.x() + btn.width()) == 16
        and tab_bar.tabRect(tab_bar.count() - 1).right() <= tab_bar.width(),
        "at 280px tabs compose beside a fully visible toggle (no overlap/clip)",
        f"overlaps={overlaps} tab rects="
        f"{[(tab_bar.tabRect(i).x(), tab_bar.tabRect(i).width()) for i in range(tab_bar.count())]} "
        f"toggle x={btn.x()} w={btn.width()} tabbar w={tab_bar.width()}",
    )
    btn.click()
    _pump(app)
    folded = view._sidebar_collapsed is True and btn.parentWidget() is meta_top
    btn.click()
    _pump(app)
    report.check(
        folded and view._sidebar_collapsed is False and btn.parentWidget() is band,
        "toggle stays clickable at the 280px minimum (fold and reopen)",
    )
    view._side_host.setFixedWidth(16777215)
    _pump(app, 8)


def _check_tab_header(view, report) -> None:
    """Item 2: the sidebar band carries the tabs; faces keep painted gaps."""
    from ui import theme

    tab_bar = view._side_tab_bar
    band = view._sidebar_header_band
    report.check(
        band.height() >= tab_bar.height() and band.height() >= band.sizeHint().height(),
        "header band fits the tab bar (no clipping at the band height)",
        f"band h={band.height()} hint={band.sizeHint().height()} "
        f"tab h={tab_bar.height()} hint={tab_bar.sizeHint().height()}",
    )
    # Uncapped means Qt's default maximum (QWIDGETSIZE_MAX): a fixed
    # height would clip the faces at larger app fonts (dv-l0u7).
    report.check(
        tab_bar.maximumHeight() == 16777215,
        "tab bar has no height cap (grows with the font)",
        f"max={tab_bar.maximumHeight()}",
    )
    img = _grab(tab_bar)
    border = theme.role("BORDER_CONTROL", "light").lower()
    # Mid-face scan row: the middle of the tab face (corners antialias).
    y = tab_bar.height() // 2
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
    # No header-band ink check: header label ink sits at x=79 from the
    # section layout alone, so an inset threshold passed with or without
    # first-column padding. The row checks below are the padding proof.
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
    report.check(
        a_row is not None and a_row >= 10, "AppTable first-column cells are inset", f"ink x={a_row}"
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


def _response_section(sid: str) -> dict:
    return {
        "id": sid,
        "kind": "metadata",
        "label": f"Field {sid}",
        "field": f"Field {sid}",
        "level": "required",
        "requirement": "x",
        "message": (
            "A paragraph long enough to wrap over several lines when the "
            "letter is narrow, so the column has real height. " * 4
        ),
        "template": "x",
        "default_message": "x",
        "finding_key": sid,
        "disposition": "",
        "included": True,
    }


def _wait_for_offset(app, row, viewport, expected: int) -> int:
    """Pump to quiescence until ``row`` sits at ``expected`` in the viewport."""
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    stable = 0
    y = row.mapTo(viewport, QPoint(0, 0)).y()
    for _ in range(600):
        QTest.qWait(10)
        app.processEvents()
        y = row.mapTo(viewport, QPoint(0, 0)).y()
        if abs(y - expected) <= 2:
            stable += 1
            if stable >= 5:
                break
        else:
            stable = 0
    return y


def _check_response_anchor(app, view, report) -> None:
    """Item 3 redux (dv-qcjj): collapse/expand keep the anchored row's offset.

    Measured on this real page composition (``DetailResponseScroll`` in
    the stacked pages, assessment card below the composer) with the real
    collapse/expand buttons. Base code (pre-fix) measured: mid-row
    collapse y=-37 -> 0, expand y -> +112; fixed code restores y=-37 in
    both directions and leaves natural top (bar 0) untouched.
    """
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    view.resize(1400, 900)
    view._show_response_page()
    composer = view._response_composer
    composer.set_data(
        [_response_section(f"s{i}") for i in range(14)],
        ruleset={"response_header": "Hello,", "response_footer": "Thank you."},
        title="A dataset",
        persistent_id="doi:10.5072/FK2/PERSISTENT",
    )
    _pump(app, 10)
    QTest.qWait(200)
    app.processEvents()
    scroll = composer._scroll_area()
    report.check(
        scroll is not None and scroll.objectName() == "DetailResponseScroll",
        "response composer scrolls in DetailResponseScroll (real page)",
        f"scroll={scroll.objectName() if scroll else None}",
    )
    if scroll is None:
        return
    bar = scroll.verticalScrollBar()
    viewport = scroll.viewport()
    target = composer._rows["s7"]

    # Natural top first: no straddling row, toggling must not scroll.
    assert bar.value() == 0
    report.check(
        composer._scroll_anchor() is None,
        "natural top has no anchor row",
        f"bar={bar.value()}",
    )
    composer._recommendations_collapse_btn.click()
    QTest.qWait(600)
    app.processEvents()
    report.check(bar.value() == 0, "collapse at natural top keeps bar=0", f"bar={bar.value()}")
    composer._collapse_show.click()
    QTest.qWait(600)
    app.processEvents()
    report.check(
        bar.value() == 0 and not composer.is_collapsed(),
        "expand at natural top keeps bar=0",
        f"bar={bar.value()} collapsed={composer.is_collapsed()}",
    )

    # Mid-row: row s7 straddles the viewport top at y=-37.
    bar.setValue(bar.value() + target.mapTo(viewport, QPoint(0, 0)).y() + 37)
    QTest.qWait(100)
    app.processEvents()
    y0 = target.mapTo(viewport, QPoint(0, 0)).y()
    before = bar.value()
    anchor = composer._scroll_anchor()
    report.check(
        y0 == -37 and anchor is not None and anchor[1] is target,
        "mid-row anchor captured at y=-37",
        f"y={y0} bar={before}",
    )
    composer._recommendations_collapse_btn.click()
    y = _wait_for_offset(app, target, viewport, -37)
    report.check(
        abs(y + 37) <= 2,
        "collapse preserves the mid-row offset",
        f"bar {before}->{bar.value()} y {y0}->{y}",
    )
    collapsed_bar = bar.value()
    composer._collapse_show.click()
    y = _wait_for_offset(app, target, viewport, -37)
    report.check(
        abs(y + 37) <= 2,
        "expand preserves the mid-row offset",
        f"bar {collapsed_bar}->{bar.value()} y -37->{y}",
    )

    # User wheel scroll during the settle window cancels the anchor
    # immediately (dv-y1kg): the bar must stay where the wheel put it.
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    QTest.qWait(600)  # let the expand settle loop finish first
    app.processEvents()
    bar.setValue(bar.value() + target.mapTo(viewport, QPoint(0, 0)).y() + 37)
    QTest.qWait(100)
    app.processEvents()
    wheel_before = bar.value()
    composer._recommendations_collapse_btn.click()
    QApplication.sendEvent(
        viewport,
        QWheelEvent(
            QPointF(20, 20),
            QPointF(20, 20),
            QPoint(0, 0),
            QPoint(0, 360),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        ),
    )
    app.processEvents()
    wheel_bar = bar.value()
    QTest.qWait(800)
    app.processEvents()
    wheel_y = target.mapTo(viewport, QPoint(0, 0)).y()
    report.check(
        wheel_bar != wheel_before and bar.value() == wheel_bar,
        "wheel scroll during settle cancels the anchor (bar kept)",
        f"bar {wheel_before}->{wheel_bar} settled->{bar.value()}",
    )
    report.check(
        abs(wheel_y + 37) > 2,
        "wheel-cancelled anchor is not restored (row offset)",
        f"y={wheel_y} bar={bar.value()}",
    )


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
    _check_response_anchor(app, view, report)

    view.close()
    app.processEvents()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
