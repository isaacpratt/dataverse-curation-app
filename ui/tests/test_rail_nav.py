"""Workflow-rail navigation (dv-6wb, dv-gs5): three section buttons.

The rail is the sole jump map: Dataset Checks, File Checks and Response.
Each button is a real QPushButton that only navigates; clicking one logs a
``nav_jump`` action and never runs a download, check or export.
"""

from pathlib import Path

import pytest

# three-button rail -> owning section (or the response page)
NAV = {
    "dataset_checks": "_dataset_checks_heading",
    "file_checks": "_file_checks_heading",
    "response": "respond",
}


@pytest.fixture
def view(qapp, tmp_path):
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    try:
        cfg = Config.load(None)
    except Exception:
        cfg = Config()
    cfg.app.workspace = tmp_path

    v = DatasetDetailView.__new__(DatasetDetailView)
    v._config = cfg
    v._pid = "doi:10.5072/FK2/NAV"
    v._report = None
    v._dl_btn = None  # type: ignore[assignment]
    v._check_btn = None  # type: ignore[assignment]
    v._jumps = []
    v._responses = []
    v._statuses = []
    v._logged = []
    v._goto_section = lambda attr: v._jumps.append(attr)  # type: ignore[method-assign]
    v._show_review_page = lambda: None  # type: ignore[method-assign]
    v._show_response_page = lambda: v._responses.append(1)  # type: ignore[method-assign]
    v._set_status = lambda msg, **_kw: v._statuses.append(msg)  # type: ignore[method-assign]
    v._log_action = lambda a, n="", d=None: v._logged.append((a, n, d))  # type: ignore[assignment]
    return v


class TestRailNavigation:
    def test_three_steps_jump_to_their_sections(self, view):
        for key, expected in NAV.items():
            view._jumps.clear()
            view._responses.clear()
            view._on_workflow_step(key)
            if expected == "respond":
                assert view._responses, f"{key}: no response-page jump"
                assert view._jumps == []
            else:
                assert view._jumps == [expected], f"{key}: {view._jumps}"

    def test_file_checks_keeps_the_rail_highlight(self, view):
        """A review-page reset must not steal the step just navigated to (dv-lzxm)."""
        active: list[str] = []

        class _Rail:
            def set_active_step(self, key: str) -> None:
                active.append(key)

        view._rail = _Rail()

        def _show_review_page() -> None:
            # The real page shades Dataset checks whenever it shows, which is
            # exactly what used to overwrite File checks.
            active.append("dataset_checks")

        view._show_review_page = _show_review_page
        view._on_workflow_step("file_checks")
        assert active[-1] == "file_checks", active
        view._jumps.clear()
        view._responses.clear()
        view._on_workflow_step("response")
        assert active[-1] == "response", active

    def test_nav_jump_is_logged_with_the_step(self, view):
        view._on_workflow_step("dataset_checks")
        assert view._logged[-1][0] == "nav_jump"
        assert view._logged[-1][2] == {"step": "dataset_checks"}

    def test_unknown_key_is_harmless(self, view):
        view._on_workflow_step("not_a_button")
        assert view._jumps == ["_dataset_checks_heading"]


class TestNavModelsRemoved:
    @staticmethod
    def _dataset_package_source() -> str:
        """All of the ui/dataset/ package source (it replaced dataset_detail.py)."""
        package = Path(__file__).resolve().parents[1] / "dataset"
        return "\n".join(p.read_text(encoding="utf-8") for p in sorted(package.glob("*.py")))

    def test_sidebar_sections_card_and_top_bar_button_are_gone(self):
        src = self._dataset_package_source()
        for forbidden in (
            "_build_nav_card",
            "_SECTION_LINKS",
            "_sections_btn",
            "_sections_menu",
            "_fill_sections_menu",
            "_sidebar_collapse_btn",
        ):
            assert forbidden not in src, forbidden

    def test_rail_is_always_present_and_single(self):
        src = self._dataset_package_source()
        assert "self._rail = WorkflowRail(" in src
        assert "rail" in src  # the rail is created unconditionally

    def test_export_reports_button_is_gone(self):
        src = self._dataset_package_source()
        assert "_history_btn" not in src
        assert "export_reports" not in src


def test_rail_links_are_left_packed_and_stable(qapp):
    """Nav-mode links stay left-packed and keep their size when clicked (2026-11-24)."""
    from ui.theme import workflow_rail_qss
    from ui.widgets import WorkflowRail

    rail = WorkflowRail(
        nav_steps=[
            ("dataset_checks", "Dataset Checks"),
            ("file_checks", "File Checks"),
            ("response", "Response"),
        ]
    )
    rail.resize(1200, 40)
    rail.show()
    for _ in range(5):
        qapp.processEvents()

    lay = rail.layout()
    assert lay is not None
    # A trailing stretch packs the links on the left instead of spreading them.
    assert lay.count() >= 4
    last = lay.itemAt(lay.count() - 1)
    assert last is not None, "the rail has a final item"
    assert last.spacerItem() is not None, "the rail ends with a stretch"

    sizes_before = {k: b.sizeHint() for k, b in rail.buttons.items()}
    positions_before = {k: b.pos() for k, b in rail.buttons.items()}
    rail.set_active_step("file_checks")
    for _ in range(5):
        qapp.processEvents()
    for k, b in rail.buttons.items():
        assert b.sizeHint() == sizes_before[k], f"{k} changed size when activated"
        assert b.pos() == positions_before[k], f"{k} moved when another tab was activated"

    sheet = workflow_rail_qss()
    assert "border-bottom: 1px solid" in sheet
    assert "border: none" in sheet


def test_rail_jump_scrolls_to_the_target_card_top(qapp, tmp_path):
    """After a rail jump, the scroll target is the target card's top (dv-6xzb)."""
    from PySide6.QtCore import QPoint

    from curation.config import Config
    from ui.dataset import DatasetDetailView
    from ui.widgets import ancestor_named

    cfg = Config()
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/NAVR",
        "Nav scroll",
        cached_metadata={"id": 1},
        cached_inventory=[],
    )
    view.resize(1200, 800)
    view.show()
    for _ in range(8):
        qapp.processEvents()
    try:
        heading = view._file_checks_heading
        card = ancestor_named(heading, "Card")
        assert card is not None, "the file-checks heading must sit in a card"
        # A rail jump targets the section heading; the scroll lands on the
        # owning card's top, clamped to the scroll range.
        view._rail.buttons["file_checks"].click()
        bar = view._scroll.verticalScrollBar()
        y = card.mapTo(view._canvas, QPoint(0, 0)).y()
        assert y > 0, "the card must sit below the page top for this test"
        clamped = min(max(0, y), bar.maximum())
        assert bar.value() == clamped, (bar.value(), clamped)
        # The card top is inside the main column viewport, at its top when
        # the scroll range is not clamped.
        viewport = view._scroll.viewport()
        y_view = card.mapTo(viewport, QPoint(0, 0)).y()
        assert 0 <= y_view <= viewport.height(), y_view
        if y <= bar.maximum():
            assert y_view == 0, y_view
    finally:
        view.close()
        view.deleteLater()
