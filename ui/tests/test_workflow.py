"""Workflow-rail state: pure derivation matrix + offscreen rail behaviour.

The derivation is Qt-free, so most tests build one dataclass and assert the
states. The rail tests construct a ``DatasetDetailView`` from cached metadata
and inventory only — no metadata worker, no network.
"""

from typing import Any

import pytest

from ui.workflow import (
    AVAILABLE,
    BLOCKED,
    CURRENT,
    DONE,
    STEP_ORDER,
    WorkflowInput,
    derive_workflow,
)


def _states(inp: Any):
    return {s.key: s.state for s in derive_workflow(inp).steps}


def test_empty_dataset_marks_metadata_current():
    states = _states(WorkflowInput())
    assert states["metadata"] == CURRENT
    assert states["changes"] == BLOCKED
    assert states["download"] == BLOCKED
    assert states["checks"] == BLOCKED
    assert states["export"] == BLOCKED
    assert states["respond"] == AVAILABLE


def test_metadata_loaded_moves_to_changes():
    states = _states(WorkflowInput(metadata_loaded=True, total_files=12))
    assert states["metadata"] == DONE
    assert states["changes"] == CURRENT
    assert states["download"] == AVAILABLE
    assert states["respond"] == AVAILABLE


def test_partial_staging_shows_the_count_as_current():
    flow = derive_workflow(
        WorkflowInput(
            metadata_loaded=True,
            changes_loaded=True,
            staged=3,
            total_files=12,
        )
    )
    states = {s.key: s.state for s in flow.steps}
    assert states["download"] == CURRENT
    assert states["checks"] == AVAILABLE
    assert flow.hint == "3/12 staged"


def test_full_staging_moves_to_checks():
    states = _states(
        WorkflowInput(
            metadata_loaded=True,
            changes_loaded=True,
            staged=12,
            total_files=12,
        )
    )
    assert states["download"] == DONE
    assert states["checks"] == CURRENT


def test_report_ready_moves_to_export():
    states = _states(
        WorkflowInput(
            metadata_loaded=True,
            changes_loaded=True,
            staged=12,
            total_files=12,
            report_ready=True,
        )
    )
    assert states["checks"] == DONE
    assert states["export"] == CURRENT


def test_exported_moves_to_respond():
    states = _states(
        WorkflowInput(
            metadata_loaded=True,
            changes_loaded=True,
            staged=12,
            total_files=12,
            report_ready=True,
            exported=True,
        )
    )
    assert states["export"] == DONE
    assert states["respond"] == CURRENT


def test_response_open_is_current_even_with_earlier_steps_outstanding():
    flow = derive_workflow(WorkflowInput(metadata_loaded=False, response_open=True))
    states = {s.key: s.state for s in flow.steps}
    assert states["respond"] == CURRENT
    assert states["metadata"] == AVAILABLE
    assert flow.hint == "Next: Metadata"


def test_decision_committed_finishes_the_workflow():
    flow = derive_workflow(
        WorkflowInput(
            metadata_loaded=True,
            changes_loaded=True,
            staged=12,
            total_files=12,
            report_ready=True,
            exported=True,
            response_open=True,
            decision_committed=True,
        )
    )
    assert all(s.state == DONE for s in flow.steps)
    assert flow.current is None
    assert flow.hint == "Workflow complete"


def test_zero_file_dataset_skips_download_but_still_runs_checks():
    states = _states(WorkflowInput(metadata_loaded=True, changes_loaded=True, total_files=0))
    assert states["download"] == DONE
    assert states["checks"] == CURRENT


def test_unknown_inventory_is_not_mistaken_for_zero_files():
    states = _states(WorkflowInput(metadata_loaded=True, inventory_ok=False, total_files=0))
    assert states["download"] != DONE


def test_step_order_and_accessible_names_are_stable():
    flow = derive_workflow(WorkflowInput(metadata_loaded=True))
    assert [s.key for s in flow.steps] == list(STEP_ORDER)
    assert flow.steps[0].accessible == "Metadata, done step"
    changes_step = flow.step_of("changes")
    assert changes_step is not None
    assert changes_step.accessible == "Changes, current step"


# -- rail widget ----------------------------------------------------------


@pytest.fixture
def detail(qapp, tmp_path):
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = ""
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/RAIL",
        "Rail dataset",
        cached_metadata={"latestVersion": {"versionState": "DRAFT"}},
        cached_inventory=[{"path": "tables/a.csv", "size": 10}],
    )
    yield view
    view.deleteLater()


def test_rail_renders_three_section_buttons_in_order(detail):
    rail = detail._rail
    assert list(rail.buttons.keys()) == ["dataset_checks", "file_checks", "response"]
    assert rail.buttons["dataset_checks"].text() == "Dataset Checks"
    assert rail.buttons["file_checks"].text() == "File Checks"
    assert rail.buttons["response"].text() == "Response"
    # The hint carries the per-dataset pass/warning pills (dv-gfx.14); the
    # toggle stays hidden because the rail has only the three sections.
    assert rail._toggle.isHidden()


def test_rail_steps_scroll_the_review_page_without_running_actions(detail, monkeypatch):
    anchors = []
    monkeypatch.setattr(detail, "_goto_section", lambda attr: anchors.append(attr))
    called = []
    monkeypatch.setattr(detail, "_on_download", lambda: called.append("download"))
    monkeypatch.setattr(detail, "_on_run_checks", lambda: called.append("checks"))

    detail._rail.buttons["dataset_checks"].click()
    assert detail._pages.currentIndex() == 0
    assert anchors[-1] == "_dataset_checks_heading"

    detail._rail.buttons["file_checks"].click()
    assert anchors[-1] == "_file_checks_heading"

    assert called == [], "rail buttons must never start a download or a check"


def test_rail_jump_scrolls_to_the_target_card_top(qapp, tmp_path):
    """A rail jump scrolls so the target card top is at the main column top (dv-6xzb)."""
    from PySide6.QtCore import QPoint

    from curation.config import Config
    from ui.dataset import DatasetDetailView
    from ui.widgets import ancestor_named

    cfg = Config()
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/SCROLL",
        "Scroll",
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
        # A rail jump targets the section heading.
        view._rail.buttons["file_checks"].click()
        bar = view._scroll.verticalScrollBar()
        y = card.mapTo(view._canvas, QPoint(0, 0)).y()
        assert y > 0
        # The scroll lands on the card top, clamped to the scroll range.
        clamped = min(max(0, y), bar.maximum())
        assert bar.value() == clamped, (bar.value(), clamped)
        # The card top is inside the main column viewport.
        viewport = view._scroll.viewport()
        y_view = card.mapTo(viewport, QPoint(0, 0)).y()
        assert 0 <= y_view <= viewport.height(), y_view
        if y <= bar.maximum():
            # Not clamped: the card top sits at the viewport top.
            assert y_view == 0, y_view
    finally:
        view.close()
        view.deleteLater()


def test_rail_respond_switches_to_the_response_page(detail):
    detail._rail.buttons["response"].click()
    assert detail._pages.currentIndex() == 1
    detail._rail.buttons["dataset_checks"].click()
    assert detail._pages.currentIndex() == 0


def test_rail_stays_fixed_when_report_and_staging_change(detail):
    detail._changes_loaded = True
    detail._staged_n = 1
    detail._staged_total = 1
    detail._report = object()
    detail._refresh_workflow()

    assert list(detail._rail.buttons) == ["dataset_checks", "file_checks", "response"]
    assert detail._check_button_text() == "Re-run Automatic Checks"

    detail._report = None
    detail._refresh_workflow()
    assert detail._check_button_text() == "Run Automatic Checks"
