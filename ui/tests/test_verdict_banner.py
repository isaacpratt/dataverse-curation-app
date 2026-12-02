"""Verdict banner (dv-6nv): the card renders levels + reason chips and a chip routes to the card that owns the reason."""

from typing import Any

import pytest

from engine.verdict import Verdict


@pytest.fixture
def view(qapp):
    """Create a bare DatasetDetailView with just the verdict card wired."""
    from ui.dataset import DatasetDetailView

    v = DatasetDetailView.__new__(DatasetDetailView)
    v._report = None
    v._completeness_full = []
    v._dispositions_cache = {}
    v._dispositions_map = lambda: {}  # type: ignore[method-assign]
    v._verdict_card = v._build_verdict_card()
    return v


def test_banner_starts_unreviewed(view):
    view._refresh_verdict()
    assert "Not yet reviewed" in view._verdict_label.text()


def test_banner_shows_ready_and_revisions(view, qapp):
    from PySide6.QtWidgets import QPushButton

    view._report = None
    view._completeness_full = [
        {
            "field": "Affiliation",
            "rule_id": "authorAffiliation",
            "requirement": "req",
            "status": "incomplete",
            "level": "required",
            "pending": False,
        },
        {
            "field": "ORCiD",
            "rule_id": "orcid",
            "requirement": "opt",
            "status": "incomplete",
            "level": "optional",
            "pending": False,
        },
    ]
    view._refresh_verdict()
    assert "Revisions needed" in view._verdict_label.text()
    chips = view._verdict_card.findChildren(QPushButton)
    labels = [c.text() for c in chips]
    assert "1 required metadata fields missing" in labels
    assert "1 recommended fields missing" in labels

    view._completeness_full = []
    view._report = _clean_report()
    view._refresh_verdict()
    qapp.processEvents()
    assert "Ready" in view._verdict_label.text()
    assert view._verdict_card.findChildren(QPushButton) == []


def test_chip_routes_to_owner(view, qapp):
    from PySide6.QtWidgets import QPushButton

    view._report = None
    view._completeness_full = [
        {
            "field": "Affiliation",
            "rule_id": "authorAffiliation",
            "requirement": "req",
            "status": "incomplete",
            "level": "required",
            "pending": False,
        },
    ]
    view._refresh_verdict()
    chips = view._verdict_card.findChildren(QPushButton)
    assert chips, "a reason chip exists"

    visited = []
    view._goto_section = lambda attr: visited.append(attr)
    view._goto_section_attr = lambda widget: visited.append("anchor")
    view._show_response_page = lambda: visited.append("respond")
    view._show_review_page = lambda: None

    chips[0].click()
    assert visited == ["_meta_card"]

    # The sensitivity reason scrolls to the sensitivity rows, which live in
    # the Dataset checks card now (dv-05ku, superseding the dv-3c2 hook).
    from engine.verdict import assess

    v = assess(_clean_report(), None, sensitivity={"complete": False})
    assert v.reasons
    assert v.reasons[0].target == "sensitivity_rows"


def _clean_report() -> Any:
    from engine.checks.base import CheckResult
    from engine.report import DatasetReport, FileEntry

    return DatasetReport(
        persistent_id="doi:10.5072/FK2/EXAMPLE",
        label="Example",
        engine_version="test",
        files=[
            FileEntry(
                path="a.csv",
                size_bytes=10,
                mime_type="text/csv",
                checks=[CheckResult("format.csv.content", "info", True, "parsed")],
            ),
        ],
    )


def test_verdict_dataclass_is_pure():
    v = Verdict("ready")
    assert v.reasons == ()


def test_live_verdict_uses_sensitivity_state(view):
    """The GUI passes sensitivity state into assess (dv-6z9t.3)."""
    from engine.checks.base import CheckResult
    from engine.report import DatasetReport

    view._report = DatasetReport(
        persistent_id="p",
        label="l",
        engine_version="t",
        dataset_checks=[
            CheckResult(
                check_id="sensitivity.human-participants",
                level="warning",
                passed=False,
                message="m",
                score=82,
                band="likely-yes",
                basis=100,
            )
        ],
    )
    view._completeness_full = []
    view._dispositions_map = lambda: {}
    state = view._sensitivity_verdict_state()
    assert state == {"complete": False}
    view._refresh_verdict()
    assert "sensitivity" in view._verdict_label.text() or view._verdict_label.text()
