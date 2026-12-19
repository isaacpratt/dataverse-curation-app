"""Regressions for the 2026-11-25 UI defect sweep.

One place for the layout contracts that were reported together: rail chrome,
sidebar card/height/overlap, full-width status block, top-aligned logs,
Tailwind theme switch, and the log highlighter following the live palette.
"""

from typing import Any

import pytest

PID = "doi:10.5072/FK2/SWEEP"


def _view(qapp: Any, tmp_path: Any) -> Any:
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(cfg, PID, "Sweep", cached_metadata={"id": 1}, cached_inventory=[])
    view.resize(1200, 800)
    view.show()
    for _ in range(8):
        qapp.processEvents()
    return view


# -- item 1: first-load dashboard fit ----------------------------------------


def test_dashboard_first_load_keeps_content_autofit(win, qapp, tmp_path):
    """Default column hiding must not be mistaken for a user drag (dv-81l)."""
    from curation.config import Config as _Config
    from ui.main_window import MainWindow as _MainWindow

    cfg = _Config()
    cfg.app.workspace = tmp_path
    fresh = _MainWindow(cfg)
    try:
        fresh.resize(1200, 800)
        fresh.show()
        for _ in range(10):
            qapp.processEvents()
        dash = fresh._dashboard
        assert dash._table._auto_fit, "constructing the queue disabled content fit"
        rows = [
            {
                "title": "A Study With A Long Descriptive Title",
                "persistent_id": "doi:10.5072/FK2/ABCDEFG",
                "contact": "Ada Lovelace",
                "date_created": "2026-11-24T16:54:20Z",
                "file_count": 12,
                "total_size_bytes": 1234567890,
                "state": "DRAFT",
                "curation_label": "Ready for review",
                "downloaded_at": "2026-11-24",
            }
        ]
        dash._all_datasets = rows
        dash._paint_rows(rows)
        for _ in range(10):
            qapp.processEvents()
        hdr = dash._table.horizontalHeader()
        first = [hdr.sectionSize(i) for i in range(hdr.count()) if not hdr.isSectionHidden(i)]
        dash._reset_queue_layout()
        for _ in range(10):
            qapp.processEvents()
        after_reset = [hdr.sectionSize(i) for i in range(hdr.count()) if not hdr.isSectionHidden(i)]
        assert first == after_reset, (first, after_reset)
    finally:
        fresh.close()
        fresh.deleteLater()


# -- item 2: the section rail ------------------------------------------------


def test_rail_is_a_white_band_with_rule_spacing_and_shadow(qapp, tmp_path):
    from PySide6.QtWidgets import QGraphicsDropShadowEffect

    view = _view(qapp, tmp_path)
    try:
        rail = view._rail
        assert isinstance(rail.graphicsEffect(), QGraphicsDropShadowEffect)
        sheet = rail.styleSheet().lower()
        assert "border-bottom" in sheet
        top = view._rail.parentWidget()
        assert top is not None
        assert top.layout() is not None
        # Flush under the nav: no card-coloured strip above the rail, so the
        # shadow falls on the page (dv-ttd7, dv-ux0z).
        assert top.layout().contentsMargins().top() == 0
    finally:
        view.close()
        view.deleteLater()


# -- item 3: full-width status block -----------------------------------------


def test_status_widget_stacks_text_bar_then_findings(qapp):
    from PySide6.QtWidgets import QVBoxLayout

    from ui.widgets import StatusWidget

    widget = StatusWidget()
    widget.set_running("Running", "7/21", 7 / 21)
    try:
        rows = widget._rows
        assert isinstance(rows, QVBoxLayout)
        items = []
        for i in range(rows.count()):
            item = rows.itemAt(i)
            assert item is not None
            items.append(item)
        # line (words), bar, chips — in that order.
        assert items[0].layout() is not None
        assert items[1].widget() is widget._bar
        assert items[2].widget() is widget._chips
        line = items[0].layout()
        assert line is not None
        # The chips own their row below the words, not a slot inside it.
        assert len(widget._chips.items()) == 0
        assert StatusWidget._clean_detail("*/*") == ""
        assert StatusWidget._clean_detail("* / *") == ""
        # A bare count is not a status message (dv-4dg5).
        assert StatusWidget._clean_detail("7/21") == ""
        assert StatusWidget._clean_detail("12 passed · 2 warnings") == "12 passed · 2 warnings"
    finally:
        widget.deleteLater()


def test_status_widget_replaces_its_chips_without_ghosts(qapp):
    """New findings replace the old ones instead of painting over them.

    ``deleteLater`` runs only when the event loop returns, so the previous
    chips used to hang at the top of their row while the replacements were
    laid out - two overlapping rows in the check-sections screenshot.
    """
    from PySide6.QtWidgets import QPushButton

    from ui.widgets import StatusWidget

    widget = StatusWidget()
    widget.set_chips([QPushButton("first"), QPushButton("second")])
    widget.show()
    try:
        for _ in range(4):
            qapp.processEvents()
        old = widget._chips.items()
        assert len(old) == 2
        widget.set_chips([QPushButton("replacement")])
        for _ in range(4):
            qapp.processEvents()
        assert len(widget._chips.items()) == 1
        assert all(not chip.isVisible() for chip in old)
        assert widget._chips.findChildren(QPushButton) == widget._chips.items()
        # The row reserves the chip's real height, not its smaller size
        # hint: a 29px row clipped the 32px chip's bottom border.
        assert widget._chips.height() >= widget._chips.items()[0].height()
    finally:
        widget.deleteLater()


def test_status_widget_owns_a_full_width_row(qapp, tmp_path):
    from PySide6.QtWidgets import QLayout

    view = _view(qapp, tmp_path)
    try:
        canvas_lay = view._canvas.layout()
        assert isinstance(canvas_lay, QLayout)
        direct = [
            item.widget()
            for i in range(canvas_lay.count())
            if (item := canvas_lay.itemAt(i)) is not None
        ]
        assert view._status_widget in direct, "status must not share the title row"
    finally:
        view.close()
        view.deleteLater()


def test_page_header_row_is_laid_out_not_collapsed(qapp, tmp_path):
    """The wrapping header keeps its height inside the scrolling canvas.

    A QBoxLayout omits height-for-width items from its own size hint, so
    the canvas sized itself without this row and it collapsed to zero:
    the DOI chip, the status pill and every header action disappeared.
    """
    view = _view(qapp, tmp_path)
    try:
        header = view._id_badge.parentWidget().parentWidget()
        assert header is not None
        assert header.height() > 0
        assert header.height() >= view._check_btn.height()
        assert view._check_btn.isVisible()
        centre = view._check_btn.mapTo(header, view._check_btn.rect().center())
        assert header.rect().contains(centre), (header.rect(), centre)
    finally:
        view.close()
        view.deleteLater()


def test_page_swap_paints_in_one_frame(qapp, tmp_path, monkeypatch):
    """The stack is suspended while its page changes, so no half-painted frame shows (dv-34xr).

    ``_show_response_page`` and ``_show_review_page`` used to call
    ``setCurrentIndex`` with updates live, so the new page's first,
    unpainted layout frame could be on screen for a moment.
    """
    view = _view(qapp, tmp_path)
    try:
        seen: list[tuple[int, bool]] = []
        original = view._pages.setCurrentIndex

        def record(index: int) -> None:
            seen.append((index, view._pages.updatesEnabled()))
            original(index)

        monkeypatch.setattr(view._pages, "setCurrentIndex", record)
        view._show_response_page()
        view._show_review_page()
        assert seen == [(1, False), (0, False)], seen
    finally:
        view.close()
        view.deleteLater()


# -- items 4, 9, 10: sidebar card, height, overlap ---------------------------


def test_sidebar_is_a_card_inside_a_spaced_host(qapp, tmp_path):
    from PySide6.QtWidgets import QFrame

    view = _view(qapp, tmp_path)
    try:
        card = view._side_card
        assert isinstance(card, QFrame)
        assert card.objectName() == "Card"
        assert view._side_stack.parent() is card
        assert view._sidebar_header_band.parent() is card
        host_lay = view._side_host.layout()
        assert host_lay.contentsMargins().left() > 0
        assert host_lay.contentsMargins().right() > 0
        assert card.maximumHeight() <= max(360, view.height() // 2 + 1)
    finally:
        view.close()
        view.deleteLater()


@pytest.mark.parametrize("width", [960, 1200, 1600])
def test_sidebar_never_draws_over_the_main_column(qapp, tmp_path, width):
    view = _view(qapp, tmp_path)
    try:
        view.resize(width, 760)
        for _ in range(4):
            qapp.processEvents()
        main = view._scroll
        side = view._side_host
        if side.isHidden():
            assert True  # folded away below the collapse width
            return
        main_rect = main.rect().translated(main.mapTo(view, main.rect().topLeft()))
        side_rect = side.rect().translated(side.mapTo(view, side.rect().topLeft()))
        assert not main_rect.intersects(side_rect), (main_rect, side_rect)
    finally:
        view.close()
        view.deleteLater()


def test_checks_content_fits_beside_an_open_sidebar(qapp, tmp_path):
    """No sideways scroll on the main column at 1200px with the sidebar open (dv-6itf)."""
    view = _view(qapp, tmp_path)
    try:
        view._sidebar_user_collapsed = False
        view.resize(1200, 800)
        for _ in range(8):
            qapp.processEvents()
        assert not view._side_host.isHidden()
        assert view._canvas.minimumSizeHint().width() <= view._scroll.viewport().width()
        assert not view._scroll.horizontalScrollBar().isVisible()
    finally:
        view.close()
        view.deleteLater()


def test_rail_band_above_the_tab_rail_is_page_coloured(qapp, tmp_path):
    """The strip around the rail is the page, so the rail's shadow fades into it (dv-ux0z)."""
    from ui.theme import role

    view = _view(qapp, tmp_path)
    try:
        top = view._rail.parentWidget()
        assert top is not None
        assert role("SURFACE_PAGE") in top.styleSheet()
        # The band itself is still the card surface.
        assert role("SURFACE_CARD") in view._rail.styleSheet()
    finally:
        view.close()
        view.deleteLater()


def test_sidebar_card_corners_are_not_painted_over(qapp, tmp_path):
    """The card radius carries the corners and the end tabs follow it (dv-f9ii, dv-qmpp)."""
    from ui.theme import RADIUS_LG, global_qss

    view = _view(qapp, tmp_path)
    try:
        # No inset ring around the tab strip: it read as a second outline.
        margins = view._side_card.layout().contentsMargins()
        assert margins.left() == 0
        assert margins.right() == 0
        assert margins.top() == 0
        sheet = global_qss("light")
        assert f"QTabBar::tab:first {{ border-top-left-radius: {RADIUS_LG}; }}" in sheet
        assert f"QTabBar::tab:last {{ border-top-right-radius: {RADIUS_LG}; }}" in sheet
    finally:
        view.close()
        view.deleteLater()


# -- item 13: top-aligned sidebar logs ---------------------------------------


def test_version_and_dataset_logs_are_top_aligned(qapp, tmp_path):
    from PySide6.QtCore import Qt

    view = _view(qapp, tmp_path)
    try:
        assert view._version_body.alignment() & Qt.AlignmentFlag.AlignTop
        body = view._dataset_log.parentWidget()
        assert body is not None
        assert body.layout() is not None
        assert body.layout().alignment() & Qt.AlignmentFlag.AlignTop
    finally:
        view.close()
        view.deleteLater()


# -- item 6: log colours follow the active theme -----------------------------


def test_log_highlighter_resolves_colours_from_live_roles(qapp, monkeypatch):
    from PySide6.QtWidgets import QPlainTextEdit

    from ui import theme
    from ui.log_panel import LogHighlighter

    original = theme.ACTIVE_THEME
    try:
        monkeypatch.setattr(theme, "ACTIVE_THEME", "light")
        view = QPlainTextEdit()
        highlighter = LogHighlighter(view.document())
        assert highlighter.line_error_format.foreground().color().name().lower() == (
            theme.role("STATE_ERROR_GRAPHIC", "light").lower()
        )
        monkeypatch.setattr(theme, "ACTIVE_THEME", "dark")
        highlighter.set_theme()
        assert highlighter.line_error_format.foreground().color().name().lower() == (
            theme.role("STATE_ERROR_GRAPHIC", "dark").lower()
        )
    finally:
        monkeypatch.setattr(theme, "ACTIVE_THEME", original)


# -- item 7: the theme switch -------------------------------------------------


def test_settings_uses_a_segmented_light_dark_system_control(win, monkeypatch):
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    pane = win._ensure_settings()
    # Changing the control autosaves now (dv-l8wf): keep the real config.json out.
    monkeypatch.setattr(pane._config, "save", lambda *a, **k: None)
    assert not hasattr(pane, "theme_mode_combo")
    assert not hasattr(pane, "auto_theme_checkbox")
    original = pane._config.app.theme_mode
    pane._theme_buttons["dark"].setChecked(True)
    assert pane._config.app.theme_mode == "dark"
    pane._theme_buttons["light"].setChecked(True)
    assert pane._config.app.theme_mode == "light"
    pane._theme_buttons["system"].setChecked(True)
    assert pane._config.app.theme_mode == "auto"
    # Restoring the original mode autosaves; nothing dirty is left behind.
    pane._theme_buttons["system" if original == "auto" else original].setChecked(True)
    pane._flush_autosave()
    assert not pane.has_unsaved_changes()


# -- item 8: settings scroll inside the card, not the page -------------------


def test_settings_tabs_scroll_inside_a_fixed_card(win, qapp):
    """Each settings tab is a frameless scroll area; the card frame stays put.

    dv-zif3: the card is a fixed frame in the window, so only the selected
    tab's content scrolls, inside the card. The pane joins the stack
    directly — there is no page-level scroll around the card anymore, and
    the old per-page height sync (which forced a page scrollbar in dv-9a40
    and clipped the Extensions table in dv-ub0) is gone.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame as _QFrame
    from PySide6.QtWidgets import QScrollArea

    win.resize(1320, 720)
    win._show_pane("settings")
    # The pane is the stack page itself: the main window no longer wraps it
    # in an outer scroll (that wrapper's page-wide bar is what item 8 was
    # about).
    assert win._stack.currentWidget() is win._settings_page
    assert win._settings_page is win._settings
    card = win._settings._card
    card_geo = card.geometry()
    for page in ("connection", "libraries", "help", "about"):
        win._settings.select_page(page)
        for _ in range(10):
            qapp.processEvents()
        # Switching tabs never moves the card: a fixed frame (dv-zif3).
        assert card.geometry() == card_geo, f"card moved on {page}"
        scroll = win._settings._page_for(page)
        assert isinstance(scroll, QScrollArea), f"{page} tab is not a scroll area"
        assert scroll.frameShape() == _QFrame.Shape.NoFrame
        assert scroll.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        assert scroll.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
        assert scroll.objectName() in (
            "ConnectionScroll",
            "LibrariesScroll",
            "HelpScroll",
            "AboutScroll",
        )


def test_settings_pane_hint_is_page_invariant(win, qapp):
    """Opening Settings never re-lays-out the window for the tallest tab.

    The old sizeHint chased the current page (dv-9a40). With per-tab scroll
    areas the pane reports one hint regardless of the selected tab, so
    switching tabs inside Settings cannot change the pane's share of the
    window.
    """
    win._show_pane("settings")
    hints = set()
    for page in ("connection", "libraries", "help", "about"):
        win._settings.select_page(page)
        for _ in range(5):
            qapp.processEvents()
        hints.add(win._settings.sizeHint().height())
    assert len(hints) == 1, hints


# -- 2026-12-02 UI polish batch ------------------------------------------------


def test_header_gap_between_chips_and_title_is_eight(qapp, tmp_path):
    """The DOI row and the title are one block with an 8px gap (dv-4f43)."""
    view = _view(qapp, tmp_path)
    try:
        header = view._header_group
        chips = header.layout().itemAt(0).widget()
        title_row = header.layout().itemAt(1)
        assert chips is not None
        assert title_row is not None
        gap = title_row.geometry().top() - (chips.geometry().top() + chips.height())
        assert gap == 8, gap
    finally:
        view.close()
        view.deleteLater()


def test_dataset_scrollbar_lanes_are_page_coloured(qapp, tmp_path):
    """No white strip down the window edge beside the cards (dv-hrb0, dv-nvt4)."""
    from PySide6.QtWidgets import QScrollArea

    from ui.theme import role

    view = _view(qapp, tmp_path)
    try:
        response_scroll = view._response_page.findChild(QScrollArea, "DetailResponseScroll")
        assert response_scroll is not None
        # Main and response lanes sit on the page; the sidebar lane sits
        # beside its flush card, so it takes the card colour (dv-b1zn) —
        # a page lane there read as a mismatched strip on the checks page.
        for scroll in (view._scroll, response_scroll):
            sheet = scroll.styleSheet()
            assert role("SURFACE_PAGE") in sheet
            assert "QScrollBar" in sheet
        side_sheet = view._side_scroll.styleSheet()
        assert role("SURFACE_CARD") in side_sheet
        assert role("SURFACE_PAGE") not in side_sheet
        # The sidebar scroll is named and scoped like the main one (dv-gzi3).
        assert view._side_scroll.objectName() == "DetailSideScroll"
        assert "QScrollArea#DetailSideScroll QScrollBar:vertical" in side_sheet
    finally:
        view.close()
        view.deleteLater()


def test_scrollbar_lane_follows_the_surface_behind_it():
    """One generator serves every surface: page, card and tinted panel (dv-nvt4)."""
    from ui.theme import role, scrollbar_surface_qss

    for theme in ("light", "dark"):
        for surface in ("SURFACE_PAGE", "SURFACE_CARD", "SURFACE_TINT"):
            sheet = scrollbar_surface_qss("QScrollArea#X", surface, theme=theme)
            assert role(surface, theme) in sheet
            assert "QScrollArea#X QScrollBar:vertical" in sheet
            assert "QScrollArea#X QScrollBar:horizontal" in sheet


def test_pane_page_wrap_keeps_page_background_and_lane(qapp):
    """PanePageScroll carries the page rule and the lane in one sheet (dv-f5yx).

    ``MainWindow._wrap_pane_page`` used to call ``set_sheet`` twice
    (page_background, then scrollbar_surface); the second sheet replaced
    the first, so the Settings pane's scroll viewport never got the page
    background rule.
    """
    from PySide6.QtWidgets import QWidget

    from ui.main_window import MainWindow
    from ui.theme import role

    scroll = MainWindow._wrap_pane_page(QWidget())
    try:
        sheet = scroll.styleSheet()
        page = role("SURFACE_PAGE")
        assert f"QScrollArea {{ background: {page};" in sheet, sheet
        assert (
            f"QScrollArea#PanePageScroll QScrollBar:vertical {{ background: {page}; }}" in sheet
        ), sheet
    finally:
        scroll.deleteLater()


def test_sidebar_header_band_matches_the_response_sidebar_header(qapp, tmp_path):
    """Both sidebar headers wear the blue tint band (dv-j4z1, dv-ckli).

    Same builder (`make_card_top_bar`) and the same SURFACE_TINT band
    registration, so the computed values match: stylesheet (resolved
    palette), contents margins and spacing. Heights follow each header's
    standard button: the dataset toggle/tabs are md (36px, dv-ckli), the
    Response collapse stays sm (32px).
    """
    from PySide6.QtWidgets import QFrame

    from ui.theme import RADIUS_LG, button_qss, global_qss

    view = _view(qapp, tmp_path)
    try:
        band = view._sidebar_header_band
        resp_top = view._response_composer._sidebar_card.findChild(QFrame, "CardTopBar")
        assert resp_top is not None
        assert band.styleSheet() == resp_top.styleSheet(), (
            band.styleSheet(),
            resp_top.styleSheet(),
        )
        margins = band.layout().contentsMargins()
        resp_margins = resp_top.layout().contentsMargins()
        assert margins == resp_margins, (margins, resp_margins)
        assert band.layout().spacing() == resp_top.layout().spacing() == 12
        # Band heights are margins + their standard button + the edge:
        # dataset 12+36+12+1=61, response 12+32+12+1=57.
        assert band.height() == 61, band.height()
        assert resp_top.sizeHint().height() == 57, resp_top.sizeHint().height()
        dataset_toggle = view._sidebar_toggle_btn
        response_toggle = view._response_composer._recommendations_collapse_btn
        assert (dataset_toggle.width(), dataset_toggle.height()) == (36, 36)
        assert (response_toggle.width(), response_toggle.height()) == (32, 32)
        # The tab buttons live in the band and wear the standard face.
        assert band.isAncestorOf(view._side_tab_bar)
        sheet = global_qss("light")
        standard = button_qss("secondary", selector="QTabBar::tab", theme="light")
        assert standard in sheet
        start = sheet.find("QTabBar::tab {")
        end = sheet.find("}", start)
        tab_rule = sheet[start : end + 1]
        assert "padding: 8px 14px" not in tab_rule
        # The first/last tab corner rules survive (dv-f9ii).
        assert f"QTabBar::tab:first {{ border-top-left-radius: {RADIUS_LG}; }}" in sheet
        assert f"QTabBar::tab:last {{ border-top-right-radius: {RADIUS_LG}; }}" in sheet
    finally:
        view.close()
        view.deleteLater()


def test_rail_tabs_share_the_nav_button_face(qapp, tmp_path):
    """One builder for the rail tabs and the top nav (dv-9njt)."""
    from ui.theme import button_qss, workflow_step_qss

    light = workflow_step_qss("nav", active=False, theme="light")
    assert light == button_qss("nav", selector="QPushButton#WorkflowStep", theme="light")
    active = workflow_step_qss("nav", active=True, theme="dark")
    assert active == button_qss("nav-active", selector="QPushButton#WorkflowStep", theme="dark")


def test_focus_ring_is_drawn_inside_the_control_edge():
    """A positive outline offset put the ring around the text (dv-ka0v)."""
    from ui.theme import global_qss, input_qss

    sheet = global_qss("light")
    assert "outline-offset: -2px;" in sheet
    assert "outline-offset: 2px;" not in sheet
    # Inputs join the same keyboard-only focusVisible arm (dv-mv52).
    for selector in (
        'QLineEdit[focusVisible="true"]',
        'QTextEdit[focusVisible="true"]',
        'QPlainTextEdit[focusVisible="true"]',
        'QComboBox[focusVisible="true"]',
        'QLineEdit#SearchField[focusVisible="true"]',
        'QCheckBox[focusVisible="true"]',
    ):
        assert selector in sheet, selector
    assert "QLineEdit:focus" not in sheet
    assert "QLineEdit#SearchField:focus" not in sheet
    # The widget-level input sheets carry the same rule: a widget sheet
    # replaces the application sheet for that widget.
    from ui.widgets import _search_field_qss

    for local in (input_qss("QLineEdit"), _search_field_qss()):
        assert "outline-offset: -2px;" in local
        assert ":focus {{" not in local


def test_sidebar_toggle_moves_between_sidebar_and_checks_headers(qapp, tmp_path):
    """Open: toggle in the sidebar header band. Closed: Dataset checks header (dv-j4z1).

    The rail-pinned placement (dv-2kty) is gone: no rail toggle host, the
    rail carries no toggle, and the one 32px button is reparented between
    the sidebar band (beside the tab buttons) and the right end of the
    Dataset checks card header. Clicking each placement round-trips.
    """
    from PySide6.QtWidgets import QFrame

    def _pump() -> None:
        for _ in range(6):
            qapp.processEvents()

    view = _view(qapp, tmp_path)
    try:
        view.resize(1400, 800)
        _pump()
        btn = view._sidebar_toggle_btn
        band = view._sidebar_header_band
        meta_top = view._meta_card.findChild(QFrame, "CardTopBar")
        assert meta_top is not None
        assert not hasattr(view, "_rail_toggle_host"), "the rail toggle host is gone"
        assert not view._rail.isAncestorOf(btn)

        # Open: in the sidebar header band, right of the tab buttons.
        view._sidebar_user_collapsed = False
        view._sync_sidebar()
        _pump()
        assert btn.parentWidget() is band
        assert band.isAncestorOf(view._side_tab_bar)
        assert btn.isVisible()
        assert (btn.width(), btn.height()) == (36, 36)
        assert btn.x() >= view._side_tab_bar.x() + view._side_tab_bar.width()
        assert band.width() - (btn.x() + btn.width()) == 16, "band right inset"
        assert not meta_top.isAncestorOf(btn)

        # Click the band placement: folds, and the same button reappears
        # at the right end of the Dataset checks header.
        btn.click()
        _pump()
        assert view._sidebar_collapsed is True
        assert btn.parentWidget() is meta_top
        assert meta_top.isAncestorOf(view._load_meta_btn)
        assert btn.isVisible()
        assert (btn.width(), btn.height()) == (36, 36)
        assert btn.x() > view._load_meta_btn.x(), "toggle sits after the header tools"
        assert meta_top.width() - (btn.x() + btn.width()) == 16, "checks-header right inset"
        assert not band.isAncestorOf(btn)

        # Click the checks-header placement: unfolds back into the band.
        btn.click()
        _pump()
        assert view._sidebar_collapsed is False
        assert btn.parentWidget() is band
        assert btn.isVisible()
        assert not meta_top.isAncestorOf(btn)
    finally:
        view.close()
        view.deleteLater()


def test_sidebar_header_composes_at_the_280px_minimum(qapp, tmp_path):
    """At 280px the tabs scroll at full hint width; the toggle stays whole (dv-ckli).

    Defined minimum behaviour: labels never elide — each tab keeps its
    full size-hint width and the tab bar's scroll buttons appear; the
    toggle sits outside the tab bar, fully visible with its 16px inset,
    and clicking it folds (then the checks-header placement reopens).
    """
    from PySide6.QtWidgets import QToolButton

    def _pump() -> None:
        for _ in range(8):
            qapp.processEvents()

    view = _view(qapp, tmp_path)
    try:
        view._sidebar_user_collapsed = False
        view.resize(1400, 800)
        _pump()
        # 304 = 280 (the sidebar minimum) + the host's 12px air each side.
        view._side_host.setFixedWidth(304)
        _pump()
        assert view._side_scroll.width() == 280, view._side_scroll.width()
        assert view._side_card.width() == 280
        band = view._sidebar_header_band
        btn = view._sidebar_toggle_btn
        tab_bar = view._side_tab_bar
        assert btn.parentWidget() is band
        assert btn.isVisible()
        assert (btn.width(), btn.height()) == (36, 36)
        assert btn.x() >= 0
        assert btn.x() + btn.width() <= band.width()
        assert band.width() - (btn.x() + btn.width()) == 16
        # The tab bar (its painted, clipped rect) never reaches the toggle.
        assert tab_bar.x() + tab_bar.width() <= btn.x()
        assert tab_bar.x() + tab_bar.width() + 12 == btn.x(), "band spacing"
        # Full hints, no elision; scroll buttons carry the overflow.
        for i in range(tab_bar.count()):
            assert tab_bar.tabRect(i).width() == tab_bar.tabSizeHint(i).width(), i
        assert any(w.isVisible() for w in tab_bar.findChildren(QToolButton)), "scroll buttons"
        # Fully visible means clickable at the minimum width.
        btn.click()
        _pump()
        assert view._sidebar_collapsed is True
        btn.click()
        _pump()
        assert view._sidebar_collapsed is False
        assert btn.parentWidget() is band
    finally:
        view.close()
        view.deleteLater()


def test_sidebar_buttons_share_standard_height_and_full_labels(qapp, tmp_path):
    """Toggle and tab faces are both the md standard height; labels fit (dv-ckli 1-2)."""
    from ui.theme import role
    from ui.widgets import BUTTON_HEIGHTS

    def _pump() -> None:
        for _ in range(8):
            qapp.processEvents()

    view = _view(qapp, tmp_path)
    try:
        view.resize(1400, 800)
        _pump()
        tab_bar = view._side_tab_bar
        btn = view._sidebar_toggle_btn
        standard = BUTTON_HEIGHTS["md"]
        assert btn.height() == standard == 36
        for i in range(tab_bar.count()):
            assert tab_bar.tabRect(i).height() == standard, i
            # The painted face is exactly the standard height (border rows).
            assert tab_bar.tabRect(i).width() >= tab_bar.tabSizeHint(i).width(), i
        img = tab_bar.grab().toImage()
        border = role("BORDER_CONTROL", "light").lower()
        rect = tab_bar.tabRect(1)
        cx = (rect.x() + rect.right()) // 2
        rows = [y for y in range(img.height()) if img.pixelColor(cx, y).name().lower() == border]
        assert rows[-1] - rows[0] + 1 == standard, rows  # top..bottom border rows span the face
        # Full labels, not "Version ...": every tab text fits its rect with
        # the face padding (10px a side) and border (1px a side) to spare.
        for i in range(tab_bar.count()):
            text_w = tab_bar.fontMetrics().horizontalAdvance(tab_bar.tabText(i))
            assert text_w <= tab_bar.tabRect(i).width() - 22, i
        # At a narrower real width (1200px window) the tabs scroll at full
        # hint width instead of eliding (defined behaviour, dv-ckli 2).
        view.resize(1200, 800)
        _pump()
        for i in range(tab_bar.count()):
            assert tab_bar.tabRect(i).width() == tab_bar.tabSizeHint(i).width(), i
    finally:
        view.close()
        view.deleteLater()


def test_sidebar_header_no_bleed_no_underline_and_blue(qapp, tmp_path):
    """Rendered pixels: tint band, no bleed between/right of tabs, no underline (dv-ckli 3-5).

    Dark is asserted on the registered band spec's computed sheet (the
    live dark-switch pixel proof runs in probe_ui_persistent's own
    process; switching the app theme here pollutes xdist workers).
    """
    from ui.theme import band_qss, role

    def _pump() -> None:
        for _ in range(10):
            qapp.processEvents()

    def _px(widget: Any, x: int, y: int) -> str:
        return str(widget.grab().toImage().pixelColor(x, y).name()).lower()

    view = _view(qapp, tmp_path)
    try:
        view.resize(1400, 800)
        _pump()
        band = view._sidebar_header_band
        tab_bar = view._side_tab_bar
        mid = band.height() // 2
        tint_light = role("SURFACE_TINT", "light").lower()
        # The band itself is the blue tint (left inset area), light…
        assert _px(band, 8, mid) == tint_light
        # …and no band colour between the faces or right of the last tab:
        # faces are contiguous and fill the tab bar at this width.
        img = band.grab().toImage()
        for i in range(tab_bar.count() - 1):
            x_between = tab_bar.x() + tab_bar.tabRect(i).right()
            assert img.pixelColor(x_between, mid).name().lower() != tint_light, i
        assert tab_bar.tabRect(tab_bar.count() - 1).right() == tab_bar.width() - 1
        # No bottom highlight on the selected tab: its bottom border row is
        # the standard control edge, not the accent.
        timg = tab_bar.grab().toImage()
        sel = tab_bar.tabRect(tab_bar.currentIndex())
        cx = (sel.x() + sel.right()) // 2
        bottom = timg.pixelColor(cx, sel.bottom()).name().lower()
        assert bottom == role("BORDER_CONTROL", "light").lower(), bottom
        assert bottom != role("ACCENT_PRIMARY", "light").lower()
        # The Response sidebar header renders the same blue (light pixels)…
        resp_top = view._response_composer._sidebar_card.findChild(type(band), "CardTopBar")
        assert resp_top is not None
        view._show_response_page()
        _pump()
        assert _px(resp_top, 8, resp_top.height() // 2) == tint_light
        # …and both bands carry the SURFACE_TINT spec whose dark repaint is
        # the dark tint (computed; rendered pixels in the probe).
        from ui import theme as _theme

        for top in (band, resp_top):
            specs = getattr(top, _theme.RETHEME_ATTR, None) or []
            assert (
                "band",
                ("SURFACE_TINT", "BORDER_SUBTLE"),
                {"selector": "QFrame#CardTopBar", "edge": "bottom"},
            ) in specs, specs
        dark_sheet = band_qss(
            "SURFACE_TINT",
            "BORDER_SUBTLE",
            selector="QFrame#CardTopBar",
            edge="bottom",
            theme="dark",
        )
        assert role("SURFACE_TINT", "dark").lower() in dark_sheet.lower()
    finally:
        view.close()
        view.deleteLater()


def test_sidebar_container_single_outline_filled_corners(qapp, tmp_path):
    """One outline line on sides/bottom; corners filled to the arc (dv-ckli 6)."""
    from ui.theme import role

    def _pump() -> None:
        for _ in range(8):
            qapp.processEvents()

    view = _view(qapp, tmp_path)
    try:
        view.resize(1400, 800)
        _pump()
        img = view._side_card.grab().toImage()
        w, h = img.width(), img.height()
        border = role("BORDER_SUBTLE", "light").lower()

        def _border_xs(y: int) -> list[int]:
            return [x for x in range(w) if img.pixelColor(x, y).name().lower() == border]

        # Panel row: exactly the host card's two side lines, nothing doubled.
        y = view._sidebar_header_band.height() + 40
        assert _border_xs(y) == [0, w - 1], _border_xs(y)[:6]
        # Bottom edge: one line at the last row, fill above it.
        xmid = w // 2
        assert img.pixelColor(xmid, h - 1).name().lower() == border
        assert img.pixelColor(xmid, h - 2).name().lower() != border
        # Corners filled inside the arc (card face), no second curve/notch:
        # samples inside each corner (clear of the shadow fringe) are card.
        card_bg = role("SURFACE_CARD", "light").lower()
        for x, y in ((8, h - 5), (12, h - 3), (w - 9, h - 5), (w - 13, h - 3)):
            assert img.pixelColor(x, y).name().lower() == card_bg, (x, y)
        # Band/panel junction: one border row (the band's bottom edge).
        col = [img.pixelColor(xmid, yy).name().lower() for yy in range(h)]
        band_bottom = view._sidebar_header_band.y() + view._sidebar_header_band.height() - 1
        junction = list(range(band_bottom - 3, band_bottom + 4))
        assert [yy for yy in junction if col[yy] == border] == [band_bottom]
    finally:
        view.close()
        view.deleteLater()


def test_sidebar_toggle_hides_on_the_response_page(qapp, tmp_path):
    """No dataset toggle on Response (dv-j4z1 rework of the dv-kez0(e) check).

    The dataset toggle folds the Review sidebar, which the Response page
    hides, so it must be invisible there in both fold states — but the
    Response page keeps its own sidebar collapse control. Returning to
    Review restores the dataset toggle in the placement its fold state
    dictates (band when open, checks header when closed).
    """
    from PySide6.QtWidgets import QFrame

    def _pump() -> None:
        for _ in range(6):
            qapp.processEvents()

    view = _view(qapp, tmp_path)
    try:
        btn = view._sidebar_toggle_btn
        band = view._sidebar_header_band
        meta_top = view._meta_card.findChild(QFrame, "CardTopBar")
        assert btn.isVisible(), "open toggle visible in the band on Review"
        assert btn.parentWidget() is band, "open toggle in the band on Review"

        view._show_response_page()
        _pump()
        assert not btn.isVisible(), "dataset toggle must hide while _in_response"
        assert view._response_composer._recommendations_collapse_btn.isVisible(), (
            "the Response sidebar keeps its own collapse control"
        )
        view._sync_sidebar()
        assert not btn.isVisible(), "a resize sync must not resurrect it on Response"

        view._show_review_page()
        _pump()
        assert btn.isVisible(), "open toggle returns on Review"
        assert btn.parentWidget() is band, "open toggle returns to the band"

        # Closed state: same hiding, and back in the checks header.
        view._sidebar_user_collapsed = True
        view._sync_sidebar()
        _pump()
        assert btn.parentWidget() is meta_top
        assert btn.isVisible()
        view._show_response_page()
        _pump()
        assert not btn.isVisible(), "closed toggle must also hide on Response"
        view._show_review_page()
        _pump()
        assert btn.isVisible(), "closed toggle returns on Review"
        assert btn.parentWidget() is meta_top, "closed toggle returns to the Dataset checks header"
    finally:
        view.close()
        view.deleteLater()


def test_log_page_is_a_standard_card(qapp):
    """The log body lives in a card and the controls in its header (dv-4f26)."""
    from PySide6.QtWidgets import QFrame

    from ui.log_panel import LogPage

    page = LogPage()
    try:
        card = page._card
        assert isinstance(card, QFrame)
        assert card.objectName() == "Card"
        top = card.findChild(QFrame, "CardTopBar")
        assert top is not None
        assert page._search.parentWidget() is top or page._search.isAncestorOf(top) is False
        assert top.isAncestorOf(page._search)
        assert top.isAncestorOf(page._live_btn)
        assert card.isAncestorOf(page._view)
    finally:
        page.close()
        page.deleteLater()


def test_log_card_header_wears_the_shared_tint(qapp):
    """The Log card header band wears the shared tint (dv-q4lc)."""
    from PySide6.QtWidgets import QFrame

    from ui import theme
    from ui.log_panel import LogPage
    from ui.theme import role

    page = LogPage()
    try:
        top = page._card.findChild(QFrame, "CardTopBar")
        assert top is not None
        sheet = top.styleSheet()
        assert role("SURFACE_TINT") in sheet, sheet
        assert "border-bottom: 1px solid" in sheet, sheet
        # The band override is registered for a live theme switch.
        specs = getattr(top, theme.RETHEME_ATTR, None) or []
        assert any(s[0] == "band" for s in specs), specs
        page.show()
        for _ in range(5):
            qapp.processEvents()
        original = theme.ACTIVE_THEME
        try:
            theme.set_active_theme("dark")
            theme.apply_theme(qapp, "dark", retheme=True)
            for _ in range(5):
                qapp.processEvents()
            dark_surface = role("SURFACE_TINT", "dark")
            dark_border = role("BORDER_SUBTLE", "dark")
            assert dark_surface in top.styleSheet(), top.styleSheet()
            assert f"border-bottom: 1px solid {dark_border}" in top.styleSheet(), top.styleSheet()
        finally:
            theme.set_active_theme(original)
            theme.apply_theme(qapp, original, retheme=True)
    finally:
        page.close()
        page.deleteLater()


def test_settings_has_an_autosave_status_line_not_a_save_footer(qapp, tmp_path, monkeypatch):
    """Autosave replaced the Save/Revert footer (dv-l8wf, dv-df8s spirit)."""
    from curation.config import Config
    from ui.settings_dialog import SettingsPane
    from ui.widgets import PaneFooter

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    cfg = Config()
    cfg.app.workspace = tmp_path
    pane = SettingsPane(cfg)
    try:
        assert pane.findChildren(PaneFooter) == []
        assert "border-top" not in pane._save_status.styleSheet()
    finally:
        pane.close()
        pane.deleteLater()
