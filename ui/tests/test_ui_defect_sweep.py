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
        assert view._side_tabs.parent() is card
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


def test_settings_uses_one_light_dark_switch(win, monkeypatch):
    from ui.settings_dialog import SettingsPane
    from ui.widgets import ToggleSwitch

    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    pane = win._ensure_settings()
    # The toggle autosaves now (dv-l8wf): keep the real config.json out.
    monkeypatch.setattr(pane._config, "save", lambda *a, **k: None)
    assert isinstance(pane.theme_toggle, ToggleSwitch)
    assert not hasattr(pane, "theme_mode_combo")
    assert not hasattr(pane, "auto_theme_checkbox")
    original = pane.theme_toggle.isChecked()
    pane.theme_toggle.setChecked(not original)
    assert pane._config.app.theme_mode in ("light", "dark")
    # Toggling back autosaves the restore; nothing dirty is left behind.
    pane.theme_toggle.setChecked(original)
    pane._flush_autosave()
    assert not pane.has_unsaved_changes()


# -- item 8: no forced page scrollbar on General -----------------------------


def test_settings_general_fits_without_a_page_scrollbar(win, qapp):
    # The shared window is resized by geometry tests; fix a standard size so
    # this measures the layout, not whatever the previous test left behind.
    win.resize(1320, 900)
    win._show_pane("settings")
    for _ in range(10):
        qapp.processEvents()
    scroll = win._settings_page
    assert scroll.verticalScrollBar().maximum() == 0, (
        f"Settings forces a page scrollbar: viewport {scroll.viewport().height()}, "
        f"pane {win._settings.sizeHint().height()}"
    )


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


def test_sidebar_tab_strip_has_the_nav_bar_height_and_button_face(qapp, tmp_path):
    """The sidebar header is 48px and its tabs wear the standard button face (dv-w89n)."""
    from ui.theme import RADIUS_LG, button_qss, global_qss

    view = _view(qapp, tmp_path)
    try:
        tab_bar = view._side_tabs.tabBar()
        assert tab_bar is not None
        assert tab_bar.height() == 48, tab_bar.height()
        sheet = global_qss("light")
        # The tab buttons carry the standard button face, not the
        # transparent/padding-only rule.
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


def test_sidebar_close_control_rides_in_the_tab_corner(qapp, tmp_path):
    """The toggle is pinned in the rail band in both states (dv-2kty).

    The tab-corner placement clipped: the 50x36 md button overflowed its
    32px corner and overlapped the last tab below ~340px of sidebar
    width, so it read as vanished (dv-0doy's report, still live). One
    fixed 32px icon button in the pinned rail band, toggled by click.
    """
    from PySide6.QtCore import Qt

    view = _view(qapp, tmp_path)
    try:
        view.resize(1100, 800)
        for _ in range(6):
            qapp.processEvents()
        btn = view._sidebar_toggle_btn
        # No corner widget competes with the tabs any more.
        assert view._side_tabs.cornerWidget(Qt.Corner.TopRightCorner) is None
        for collapsed in (False, True):
            view._sidebar_user_collapsed = collapsed
            view._sync_sidebar()
            for _ in range(4):
                qapp.processEvents()
            assert btn.parentWidget() is view._rail_toggle_host
            assert btn.isVisible()
            assert (btn.width(), btn.height()) == (32, 32), (btn.width(), btn.height())
            # Fully inside the pinned band, never inside the scrolling column.
            assert not view._scroll.isAncestorOf(view._rail_toggle_host)
            band = view._rail
            centre = btn.mapTo(band, btn.rect().center())
            assert band.rect().contains(centre), (band.rect(), centre)
        # Clicking toggles the fold in both directions.
        view._sidebar_user_collapsed = False
        view._sync_sidebar()
        btn.click()
        for _ in range(4):
            qapp.processEvents()
        assert view._sidebar_collapsed is True
        btn.click()
        for _ in range(4):
            qapp.processEvents()
        assert view._sidebar_collapsed is False
    finally:
        view.close()
        view.deleteLater()


def test_sidebar_toggle_hides_on_the_response_page(qapp, tmp_path):
    """The rail toggle folds the hidden Review sidebar on Response: hide it."""
    view = _view(qapp, tmp_path)
    try:
        btn = view._sidebar_toggle_btn
        assert btn.isVisible(), "toggle visible on the Review page"
        view._show_response_page()
        for _ in range(4):
            qapp.processEvents()
        assert not btn.isVisible(), "toggle must hide while _in_response"
        view._sync_sidebar()
        assert not btn.isVisible(), "a resize sync must not resurrect it on Response"
        view._show_review_page()
        for _ in range(4):
            qapp.processEvents()
        assert btn.isVisible(), "toggle returns on the Review page"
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

    monkeypatch.setattr(SettingsPane, "_start_size_worker", lambda self, **_kw: None)
    cfg = Config()
    cfg.app.workspace = tmp_path
    pane = SettingsPane(cfg)
    try:
        assert pane.findChildren(PaneFooter) == []
        assert "border-top" not in pane._save_status.styleSheet()
    finally:
        pane.close()
        pane.deleteLater()
