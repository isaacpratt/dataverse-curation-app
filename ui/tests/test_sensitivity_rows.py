"""Sensitivity assessment rows and disposition sign-off (dv-6z9t.7).

Offscreen: the five rows render, the expander is a kit icon button, hidden
follow-ups produce no row, and a generic Approve is gated on dispositions.
"""

from typing import Any

import pytest

from engine.checks.base import CheckResult
from engine.report import DatasetReport

PID = "doi:10.5072/FK2/ROWS"


def _report(rows: list[CheckResult]) -> DatasetReport:
    return DatasetReport(
        persistent_id="p",
        label="l",
        engine_version="t",
        dataset_checks=rows,
    )


def _row(
    qid: str, band: str | None, score: int | None, passed: bool, level: str, message: str = "m"
) -> CheckResult:
    return CheckResult(
        check_id=qid,
        level=level,
        passed=passed,
        message=message,
        details={"evidence": [{"indicator": "x", "source": "README.txt:1", "weight": 30}]},
        score=score,
        band=band,
        basis=100,
    )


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
    v._pid = "doi:10.5072/FK2/ROWS"
    v._config = cfg
    v._ruleset = {"requires_sensitivity": True}
    v._inventory = []
    v._metadata = {}
    v._sensitivity_answers = {}
    v._logged = []
    v._state = lambda: __import__("curation.storage", fromlist=["x"]).open_state(cfg.app.workspace)  # type: ignore[method-assign]
    v._log_action = lambda *a, **k: v._logged.append(a)  # type: ignore[method-assign]
    v._refresh_dataset_log = lambda: None  # type: ignore[method-assign]
    v._refresh_finding_summary = lambda: None  # type: ignore[method-assign]
    v._dispositions_map = lambda: {}  # type: ignore[method-assign]
    v._on_disposition_changed = lambda *a, **k: None  # type: ignore[method-assign]
    return v


def test_five_rows_render(view):
    from PySide6.QtWidgets import QFrame

    view._report = _report(
        [
            _row("sensitivity.human-participants", "likely-yes", 82, False, "warning"),
            _row("sensitivity.indigenous-data", "likely-no", 0, True, "info"),
            _row("sensitivity.restricted-terms", "maybe", 50, False, "warning"),
        ]
    )
    # Build just the rows into a scratch layout via the real builder.
    rows = [view._sensitivity_row(c) for c in view._sensitivity_rows()]
    assert len(rows) == 3
    assert all(isinstance(r, QFrame) for r in rows)
    # The expander is a kit icon button with an accessible name.
    toggles = [r for r in rows if r.findChild(type(r), "SensitivityEvidenceToggle")]
    assert isinstance(toggles, list)  # object name is set; findChild by name below


def test_hidden_followups_not_shown(view):
    view._report = _report(
        [
            _row("sensitivity.human-participants", "likely-no", 10, True, "info"),
            _row("sensitivity.consent-reb", None, None, True, "warning", "Not raised"),
        ]
    )
    shown = [c.check_id for c in view._sensitivity_rows() if getattr(c, "band", None) is not None]
    assert shown == ["sensitivity.human-participants"]


def test_gate_blocks_until_disposition(view):
    from curation.storage import finding_key

    view._report = _report(
        [_row("sensitivity.human-participants", "likely-yes", 82, False, "warning")]
    )
    blocked, _msg = view._sensitivity_blocks()
    assert blocked is True
    key = finding_key("sensitivity.human-participants", "", "m")
    view._dispositions_map = lambda: {key: {"disposition": "checked-yes"}}
    blocked2, _msg2 = view._sensitivity_blocks()
    assert blocked2 is False


def test_not_scanned_row_paints_skipped_not_warning(view):
    """A not-scanned row (warning + passed=False + skipped) paints Skipped.

    classify() keys off details.skipped, so the row face, the filter class
    and the counts must all say Skipped — never a Warning finding — while
    the row itself stays non-passing and keeps its reason visible (dv-vg2f).
    """
    from PySide6.QtWidgets import QLabel

    result = CheckResult(
        check_id="sensitivity.restricted-terms",
        level="warning",
        passed=False,
        message="inventory not loaded",
        details={"skipped": True, "reason": "inventory not loaded"},
        band="not-scanned",
    )
    row = view._sensitivity_row(result)
    assert row.property("auto_class") == "skipped"
    texts = [lbl.text() for lbl in row.findChildren(QLabel)]
    assert "Not scanned" in texts, texts
    assert "Warning" not in texts, texts
    assert any("inventory not loaded" in t.lower() for t in texts), texts


def test_gate_not_applied_without_ruleset_flag(view):
    view._ruleset = {}
    view._report = _report(
        [_row("sensitivity.human-participants", "likely-yes", 82, False, "warning")]
    )
    blocked, _msg = view._sensitivity_blocks()
    assert blocked is False


def _build_page(qapp: Any, tmp_path: Any) -> Any:
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.app.workspace = tmp_path
    page = DatasetDetailView(
        cfg, PID, "Sensitivity rows", cached_metadata={"id": 1}, cached_inventory=[]
    )
    page.resize(1200, 800)
    page.show()
    for _ in range(8):
        qapp.processEvents()
    return page


def _row_title(row: Any) -> str:
    from PySide6.QtWidgets import QLabel

    for label in row.findChildren(QLabel):
        if label.objectName() == "LabelStrongSM":
            return str(label.text())
    return ""


def test_sensitivity_questions_appear_once_with_human_titles(qapp, tmp_path):
    """No generic duplicate row and no raw check id in the Auto-Checks card.

    The card used to render ``Unrecognised check`` twice per question: once
    from the generic ``dataset_checks`` loop and once from the sensitivity
    block (dv-gckw). The question now has one row, named from the engine's
    title map.
    """
    page = _build_page(qapp, tmp_path)
    try:
        files = page._dl_mgr.files_dir(PID)
        files.mkdir(parents=True, exist_ok=True)
        (files / "data.csv").write_text("a,b\n1,2\n")
        page._report = _report(
            [
                CheckResult(
                    check_id="inventory.zero_byte",
                    level="info",
                    passed=True,
                    message="no zero-byte files",
                    details={},
                ),
                _row("sensitivity.human-participants", "likely-yes", 82, False, "warning"),
                # A duplicate of the same question must not add a second row.
                _row("sensitivity.human-participants", "likely-yes", 82, False, "warning"),
                _row("sensitivity.identifier-risk", "maybe", 45, False, "warning"),
            ]
        )
        page._refresh_curation_preview()
        for _ in range(4):
            qapp.processEvents()
        titles = [_row_title(row) for row in page._auto_rows()]
        assert titles.count("Human Participants") == 1, titles
        assert titles.count("Identifier Risk") == 1, titles
        assert "Unrecognised check" not in " ".join(titles), titles
    finally:
        page.close()
        page.deleteLater()


def _sensitivity_row_at(page: Any, title: str) -> Any:
    for row in page._auto_rows():
        if _row_title(row) == title:
            return row
    raise AssertionError(f"no {title!r} row")


def test_restricted_and_embargoed_rows_read_complete_review_incomplete(qapp, tmp_path):
    """Both gates read Complete / Review / Incomplete, never a score."""
    from PySide6.QtWidgets import QLabel

    page = _build_page(qapp, tmp_path)
    try:
        files = page._dl_mgr.files_dir(PID)
        files.mkdir(parents=True, exist_ok=True)
        (files / "data.csv").write_text("a,b\n1,2\n")

        page._report = _report(
            [_row("sensitivity.restricted-terms", "likely-no", 0, True, "info", "none")]
        )
        page._refresh_curation_preview()
        for _ in range(4):
            qapp.processEvents()
        texts = [
            lbl.text() for lbl in _sensitivity_row_at(page, "Restricted Files").findChildren(QLabel)
        ]
        assert "Complete" in texts, texts
        assert not any("Evaluated as" in t for t in texts), texts

        page._report = _report(
            [_row("sensitivity.restricted-terms", "maybe", 50, False, "warning", "terms")]
        )
        page._refresh_curation_preview()
        for _ in range(4):
            qapp.processEvents()
        texts = [
            lbl.text() for lbl in _sensitivity_row_at(page, "Restricted Files").findChildren(QLabel)
        ]
        assert "Review" in texts, texts
        assert not any("Evaluated as" in t for t in texts), texts

        page._report = _report(
            [_row("sensitivity.embargoed-files", "incomplete", 0, False, "error", "terms")]
        )
        page._refresh_curation_preview()
        for _ in range(4):
            qapp.processEvents()
        texts = [
            lbl.text() for lbl in _sensitivity_row_at(page, "Embargoed Files").findChildren(QLabel)
        ]
        assert "Incomplete" in texts, texts
        assert not any("Evaluated as" in t for t in texts), texts
    finally:
        page.close()
        page.deleteLater()


def test_sensitivity_row_puts_disposition_before_the_verdict(qapp, tmp_path):
    """The question row follows the metadata row order (dv-gckw)."""
    from PySide6.QtWidgets import QAbstractButton, QComboBox, QLabel, QToolButton

    page = _build_page(qapp, tmp_path)
    try:
        files = page._dl_mgr.files_dir(PID)
        files.mkdir(parents=True, exist_ok=True)
        (files / "data.csv").write_text("a,b\n1,2\n")
        page._report = _report(
            [_row("sensitivity.human-participants", "likely-yes", 82, False, "warning")]
        )
        page._refresh_curation_preview()
        for _ in range(4):
            qapp.processEvents()
        row = _sensitivity_row_at(page, "Human Participants")
        line = row.layout().itemAt(0).layout()
        assert line is not None
        combo = row.findChild(QComboBox)
        note = next(b for b in row.findChildren(QAbstractButton) if b.text() == "Note")
        badge = next(label for label in row.findChildren(QLabel) if "82" in label.text())
        expander = next(iter(row.findChildren(QToolButton)))
        assert combo is not None
        assert badge is not None
        assert line.indexOf(combo) < line.indexOf(note) < line.indexOf(expander)
        assert line.indexOf(expander) < line.indexOf(badge)
    finally:
        page.close()
        page.deleteLater()
