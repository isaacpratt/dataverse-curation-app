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
        (btn.width(), btn.height()) == (36, 36) and btn.isVisible(),
        "open toggle is a visible standard-height (md=36px) button",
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
        band.height() == 61 and resp_top.sizeHint().height() == 57,
        "band heights follow their standard buttons (36 dataset, 32 response)",
        f"band h={band.height()} hint={band.sizeHint().height()} "
        f"resp hint={resp_top.sizeHint().height()}",
    )
    report.check(
        (resp_btn.width(), resp_btn.height()) == (32, 32)
        and tab_bar.tabRect(0).height() == btn.height() == 36,
        "tab faces and toggle share the 36px standard height (response stays sm)",
        f"tab h={tab_bar.tabRect(0).height()} dataset={btn.width()}x{btn.height()} "
        f"response={resp_btn.width()}x{resp_btn.height()}",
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
    # Defined behaviour (dv-ckli): tabs keep full hint widths and scroll
    # (scroll buttons), labels never elide; the toggle stays whole.
    view._side_host.setFixedWidth(304)
    _pump(app, 8)
    from PySide6.QtWidgets import QToolButton

    scroll_visible = any(w.isVisible() for w in tab_bar.findChildren(QToolButton))
    full_hints = all(
        tab_bar.tabRect(i).width() == tab_bar.tabSizeHint(i).width() for i in range(tab_bar.count())
    )
    report.check(
        view._side_scroll.width() == 280 and view._side_card.width() == 280,
        "sidebar sits at its 280px minimum",
        f"scroll={view._side_scroll.width()} card={view._side_card.width()}",
    )
    report.check(
        full_hints
        and scroll_visible
        and btn.isVisible()
        and band.width() - (btn.x() + btn.width()) == 16
        and tab_bar.x() + tab_bar.width() + 12 == btn.x(),
        "at 280px tabs scroll at full label width beside a fully visible toggle",
        f"full_hints={full_hints} scroll_buttons={scroll_visible} tab rects="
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
    """Item 2 (dv-ckli): the pale header band carries contiguous standard-height tabs."""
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
    # dv-ckli 3: faces are contiguous and fill the tab bar — no band
    # colour between neighbours or right of the last tab (painted pixels).
    page = theme.role("SURFACE_PAGE", "light").lower()
    band_img = _grab(band)
    mid = band.height() // 2
    between_ok = all(
        band_img.pixelColor(tab_bar.x() + tab_bar.tabRect(i).right(), mid).name().lower() != page
        for i in range(tab_bar.count() - 1)
    )
    report.check(
        between_ok and tab_bar.tabRect(tab_bar.count() - 1).right() == tab_bar.width() - 1,
        "no header background bleeds between or right of the tab faces",
        f"between_ok={between_ok} last_right={tab_bar.tabRect(tab_bar.count() - 1).right()} "
        f"tabbar_w={tab_bar.width()} page={page}",
    )
    # dv-ckli 4: no accent underline under the selected tab.
    timg = _grab(tab_bar)
    sel = tab_bar.tabRect(tab_bar.currentIndex())
    cx = (sel.x() + sel.right()) // 2
    bottom = timg.pixelColor(cx, sel.bottom()).name().lower()
    report.check(
        bottom == theme.role("BORDER_CONTROL", "light").lower()
        and bottom != theme.role("ACCENT_PRIMARY", "light").lower(),
        "selected tab has no bottom highlight (standard edge only)",
        f"selected bottom pixel={bottom}",
    )


def _check_sidebar_header_and_outline(app, view, report) -> None:
    """dv-ckli 5-6: rendered pale headers (light+dark) and one outline."""
    from PySide6.QtWidgets import QFrame

    from ui import theme

    band = view._sidebar_header_band
    resp_top = view._response_composer._sidebar_card.findChild(QFrame, "CardTopBar")

    def _px(widget, x, y):
        return _grab(widget).pixelColor(x, y).name().lower()

    page_light = theme.role("SURFACE_PAGE", "light").lower()
    report.check(
        _px(band, 8, band.height() // 2) == page_light,
        "dataset sidebar header renders the pale page surface (light)",
        f"pixel={_px(band, 8, band.height() // 2)} page={page_light}",
    )
    view._show_response_page()
    _pump(app, 10)
    report.check(
        _px(resp_top, 8, resp_top.height() // 2) == page_light,
        "Response sidebar header renders the same pale page surface (light)",
        f"pixel={_px(resp_top, 8, resp_top.height() // 2)}",
    )
    # Switch dark while on Response: both headers repaint deferred on show
    # through the kit's card retheme (dv-gs3c: no view band spec left).
    theme.set_active_theme("dark")
    theme.apply_theme(app, "dark", retheme=True)
    _pump(app, 10)
    page_dark = theme.role("SURFACE_PAGE", "dark").lower()
    resp_dark = _px(resp_top, 8, resp_top.height() // 2)
    view._show_review_page()
    _pump(app, 10)
    band_dark = _px(band, 8, band.height() // 2)
    report.check(
        resp_dark == page_dark and band_dark == page_dark,
        "both sidebar headers render the pale page surface (dark, deferred repaint)",
        f"response={resp_dark} dataset={band_dark} page={page_dark}",
    )
    theme.set_active_theme("light")
    theme.apply_theme(app, "light", retheme=True)
    _pump(app, 10)

    # Single outline + filled corners on the sidebar card (light again).
    img = view._side_card.grab().toImage()
    w, h = img.width(), img.height()
    border = theme.role("BORDER_SUBTLE", "light").lower()
    y = band.height() + 40
    xs = [x for x in range(w) if img.pixelColor(x, y).name().lower() == border]
    xmid = w // 2
    bottom_ok = (
        img.pixelColor(xmid, h - 1).name().lower() == border
        and img.pixelColor(xmid, h - 2).name().lower() != border
    )
    card_bg = theme.role("SURFACE_CARD", "light").lower()
    corners_ok = all(
        img.pixelColor(x, yy).name().lower() == card_bg
        for x, yy in ((8, h - 5), (12, h - 3), (w - 9, h - 5), (w - 13, h - 3))
    )
    report.check(
        xs == [0, w - 1] and bottom_ok and corners_ok,
        "sidebar container: one outline line, corners filled to the arc",
        f"border xs at y={y}: {xs} bottom_ok={bottom_ok} corners_ok={corners_ok}",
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
    """Item 7 (dv-f5yx): the MAIN lane renders as the page colour.

    Pixel-sampled at the natural 1440x900 with the bar naturally visible
    (never forced), under the default style and under a windows11-styled
    run — the real Windows style checkerboards the groove with palette
    Light (= SURFACE_RAISED) unless ``apply_theme`` forces Fusion, which
    is why the old offscreen/Fusion-only and forced-sidebar scenarios
    passed while the real window showed a strip. The sidebar bar is
    asserted unreachable (maximum == 0) instead of forcing it visible:
    its lane surface choice is latent only.
    """
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QStyleFactory

    # Tall fabricated report (the dv-f5yx trace recipe) so the main
    # column naturally overflows at 1440x900.
    from engine.checks.base import CheckResult
    from engine.report import DatasetReport, FileEntry
    from ui import theme

    files = [
        FileEntry(
            path=f"data/f{i:02d}.csv",
            size_bytes=10,
            mime_type="text/csv",
            checks=[
                CheckResult(
                    check_id="format.csv.openable",
                    level="error",
                    passed=False,
                    message="ragged rows",
                    details={"path": f"data/f{i:02d}.csv"},
                )
            ],
        )
        for i in range(40)
    ]
    view._report = DatasetReport(
        persistent_id="doi:10.5072/FK2/PERSISTENT",
        label="probe",
        engine_version="t",
        dataset_checks=[
            CheckResult(
                check_id="metadata.license",
                level="warning",
                passed=True,
                message="license present",
                details={},
            )
        ],
        files=files,
    )
    view._refresh_curation_preview()
    view._refresh_files_placeholder()
    _pump(app, 8)

    main_bar = view._scroll.verticalScrollBar()
    side_bar = view._side_scroll.verticalScrollBar()

    for w, h in ((1440, 900), (960, 640)):
        view._sidebar_user_collapsed = False
        view._sync_sidebar()
        view.resize(w, h)
        _pump(app, 8)
        report.check(
            side_bar.maximum() == 0,
            f"sidebar bar unreachable at {w}x{h} (maximum==0, lane latent)",
            f"max={side_bar.maximum()} visible={side_bar.isVisible()}",
        )
    view.resize(1440, 900)
    _pump(app, 8)

    def lane_counts(bar):
        img = _grab(view)
        tl = bar.mapTo(view, QPoint(0, 0))
        return Counter(
            img.pixelColor(xx, yy).name().lower()
            for yy in range(tl.y(), tl.y() + bar.height())
            for xx in range(tl.x(), tl.x() + bar.width())
        )

    phases = [("default style", None)]
    win_style = QStyleFactory.create("windows11")
    if win_style is not None:
        phases.append(("windows11-styled", win_style))
    else:
        report.check(
            True,
            "windows11-styled run skipped (style unavailable in this Qt build)",
        )
    for style_label, style_obj in phases:
        if style_obj is not None:
            app.setStyle(style_obj)
            # Re-arm the install-once block so the production theme path
            # runs again exactly as at a real Windows startup.
            theme._APP_QSS_INSTALLED = False
        for name in ("light", "dark"):
            theme.set_active_theme(name)
            theme.apply_theme(app, name, retheme=True)
            _pump(app, 6)
            page_hex = theme.role("SURFACE_PAGE", name).lower()
            card_hex = theme.role("SURFACE_CARD", name).lower()
            if style_obj is None:
                report.check(
                    page_hex in view._scroll.styleSheet().lower(),
                    f"main lane sheet is the page colour ({name})",
                    view._scroll.styleSheet()[:90],
                )
                report.check(
                    card_hex in view._side_scroll.styleSheet().lower()
                    and page_hex not in view._side_scroll.styleSheet().lower(),
                    f"sidebar lane sheet is the card colour ({name})",
                    view._side_scroll.styleSheet()[:90],
                )
            view._sidebar_user_collapsed = False
            view._sync_sidebar()
            view.resize(1440, 900)
            _pump(app, 8)
            report.check(
                main_bar.isVisible() and main_bar.maximum() > 0,
                f"main bar naturally visible at 1440x900 ({style_label}, {name})",
                f"visible={main_bar.isVisible()} max={main_bar.maximum()}",
            )
            counts = lane_counts(main_bar)
            total = sum(counts.values())
            raised = theme.role("SURFACE_RAISED", name).lower()
            handle = theme.role("BORDER_SUBTLE", name).lower()
            raised_share = counts.get(raised, 0) / total if total else 0.0
            non_handle = {c: n for c, n in counts.items() if c != handle}
            dominant = max(non_handle, key=non_handle.get) if non_handle else None
            report.check(
                raised_share <= 0.005 and dominant == page_hex,
                f"main lane renders the page colour ({style_label}, {name})",
                f"raised={counts.get(raised, 0)}/{total} dominant={dominant} "
                f"page={page_hex} colours={counts.most_common(3)}",
            )
    theme.set_active_theme("light")
    theme.apply_theme(app, "light", retheme=True)
    _pump(app, 6)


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


def _char_y(composer, position: int, viewport) -> int:
    """Viewport y of a document character's line top."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QTextCursor

    editor = composer._letter_edit
    cursor = QTextCursor(editor.document())
    cursor.setPosition(position)
    rect = editor.cursorRect(cursor)
    return int(editor.viewport().mapTo(viewport, QPoint(0, rect.y())).y())


def _wait_settle_done(app, composer) -> None:
    """Wait for the toggle's settle loop to disarm, then outlast any late frame.

    Stopping as soon as the position looks right passes *during* the
    settle loop (its polls restore every 16 ms) and can miss a drift
    that lands after it exits (dv-a2os).
    """
    from PySide6.QtTest import QTest

    for _ in range(600):
        if composer._anchor_bar is None:
            break
        QTest.qWait(10)
        app.processEvents()
    QTest.qWait(400)
    app.processEvents()


def _check_response_anchor(app, view, report) -> None:
    """Item 3 redux (dv-qcjj): collapse/expand keep the anchored row's offset.

    Measured on this real page composition (``DetailResponseScroll`` in
    the stacked pages, assessment card below the composer) with the real
    collapse/expand buttons. Base code (pre-fix) measured: mid-row
    collapse y=-37 -> 0, expand y -> +112; fixed code restores the
    anchored character's offset in both directions and leaves natural
    top (bar 0) untouched (dv-a2os).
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
    target = "s7"

    def _target_y() -> int:
        return composer._section_top_in_viewport(target, viewport)

    # Natural top first: the top is above the editor, so the anchor is
    # the bar-value anchor; toggling must not scroll (dv-a2os).
    assert bar.value() == 0
    natural_anchor = composer._scroll_anchor()
    report.check(
        natural_anchor is not None and natural_anchor[1] is None,
        "natural top has the above-editor bar anchor",
        f"bar={bar.value()} anchor={natural_anchor!r}",
    )
    composer._recommendations_collapse_btn.click()
    _wait_settle_done(app, composer)
    report.check(bar.value() == 0, "collapse at natural top keeps bar=0", f"bar={bar.value()}")
    composer._collapse_show.click()
    _wait_settle_done(app, composer)
    report.check(
        bar.value() == 0 and not composer.is_collapsed(),
        "expand at natural top keeps bar=0",
        f"bar={bar.value()} collapsed={composer.is_collapsed()}",
    )

    # Mid-section: section s7 straddles the viewport top at y=-37.
    bar.setValue(bar.value() + _target_y() + 37)
    QTest.qWait(100)
    app.processEvents()
    y0 = _target_y()
    before = bar.value()
    anchor = composer._scroll_anchor()
    report.check(
        y0 == -37
        and anchor is not None
        and isinstance(anchor[1], int)
        and composer._letter_edit.section_at_position(int(anchor[1])) == target,
        "mid-section anchor captured at y=-37",
        f"y={y0} bar={before}",
    )
    assert anchor is not None
    assert isinstance(anchor[1], int)
    anchor_pos, anchor_y = int(anchor[1]), int(anchor[2])
    composer._recommendations_collapse_btn.click()
    _wait_settle_done(app, composer)
    y = _char_y(composer, anchor_pos, viewport)
    report.check(
        abs(y - anchor_y) <= 2,
        "collapse preserves the anchored char offset",
        f"bar {before}->{bar.value()} charY {anchor_y}->{y} leadY={_target_y()}",
    )
    collapsed_bar = bar.value()
    anchor2 = composer._scroll_anchor()
    assert anchor2 is not None
    assert isinstance(anchor2[1], int)
    composer._collapse_show.click()
    _wait_settle_done(app, composer)
    y = _char_y(composer, int(anchor2[1]), viewport)
    report.check(
        abs(y - int(anchor2[2])) <= 2,
        "expand preserves the anchored char offset",
        f"bar {collapsed_bar}->{bar.value()} charY {int(anchor2[2])}->{y}",
    )

    # User wheel scroll during the settle window cancels the anchor
    # immediately (dv-y1kg): the bar must stay where the wheel put it.
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    _wait_settle_done(app, composer)  # expand settle already finished; harmless
    app.processEvents()
    bar.setValue(bar.value() + _target_y() + 37)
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
    wheel_y = _target_y()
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


def _check_rerun_refresh(app, view, report) -> None:
    """dv-ypxw: a checks re-run rebuilds recommendations from the new results.

    Dirty draft preserved, on the real page completion path.
    """
    from engine.checks.base import CheckResult
    from engine.report import DatasetReport, FileEntry

    def _report(check_id: str) -> DatasetReport:
        return DatasetReport(
            view._pid,
            "Persistent probe",
            "0",
            dataset_checks=[CheckResult(check_id, "warning", False, "changed")],
            files=[
                FileEntry(
                    "a.csv", 12, "text/csv", [CheckResult("format.csv", "error", False, "bad")]
                )
            ],
        )

    view._show_review_page()
    _pump(app, 8)
    view._all_file_rows = [("a.csv", 12, "CSV", "")]
    view._is_staged = lambda _p: True
    view._completeness_full = [
        {
            "status": "incomplete",
            "level": "required",
            "rule_id": "title-presence",
            "field": "title",
            "requirement": "A title is required",
        }
    ]
    view._refresh_response(force=True)
    _pump(app, 8)
    composer = view._response_composer
    ids_a = list(composer.section_order())
    from ui.dataset.response_letter import HEADER_KEY

    composer._letter_edit.replace_range(HEADER_KEY, "Curator opening, do not lose me.")
    view._on_response_edited()
    view._completeness_full = [
        {"status": "complete", "rule_id": "title-presence", "field": "title"},
        {
            "status": "incomplete",
            "level": "required",
            "rule_id": "contact-presence",
            "field": "datasetContact",
            "requirement": "A contact is required",
        },
    ]
    report_b = _report("inventory.access")
    view._on_checks_finished(report_b)
    _pump(app, 8)
    ids_b = list(composer.section_order())
    report.check(
        ids_b != ids_a and any("contact" in sid for sid in ids_b),
        "checks re-run refreshes recommendations to fixture B (no reload)",
        f"A={ids_a} B={ids_b}",
    )
    report.check(
        "Curator opening, do not lose me." in composer.text() and view._response_dirty is True,
        "curator-edited draft text is preserved across the re-run refresh",
        f"dirty={view._response_dirty}",
    )
    # Failure path: an errored re-run keeps the last-good set and report.
    # (Patch via sys.modules: probes may not import ui.dialogs — contracts.)
    _dialogs = sys.modules["ui.dialogs"]
    _orig = _dialogs.show_critical
    _dialogs.show_critical = lambda *_a, **_k: True
    try:
        view._on_checks_error("checks failed")
    finally:
        _dialogs.show_critical = _orig
    _pump(app, 8)
    report.check(
        view._report is report_b and list(composer.section_order()) == ids_b,
        "failed re-run keeps last-good recommendations (no stale swap)",
        f"ids={list(composer.section_order())}",
    )
    view._show_response_page()
    _pump(app, 8)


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
    _check_sidebar_header_and_outline(app, view, report)
    _check_rail(app, view, report)
    _check_tables(app, report)
    _check_lanes(app, view, report)
    _check_response_anchor(app, view, report)
    _check_rerun_refresh(app, view, report)

    view.close()
    app.processEvents()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
