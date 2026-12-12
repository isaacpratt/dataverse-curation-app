"""Sensitivity gate (dv-6z9t): the Approve gate follows dispositions, not the old card."""

import pytest

from engine.checks.base import CheckResult
from engine.report import DatasetReport


def _report(rows) -> DatasetReport:
    return DatasetReport(
        persistent_id="p",
        label="l",
        engine_version="t",
        dataset_checks=rows,
    )


def _row(qid, band, score, passed, level, message="m") -> CheckResult:
    return CheckResult(
        check_id=qid,
        level=level,
        passed=passed,
        message=message,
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
    v._pid = "doi:10.5072/FK2/GATE"
    v._config = cfg
    v._ruleset = {}
    v._report = None
    v._inventory = []
    v._logged = []
    v._state = lambda: __import__("curation.storage", fromlist=["x"]).open_state(cfg.app.workspace)  # type: ignore[method-assign]
    v._log_action = lambda *a, **k: v._logged.append(a)  # type: ignore[method-assign]
    v._refresh_dataset_log = lambda: None  # type: ignore[method-assign]
    v._refresh_finding_summary = lambda: None  # type: ignore[method-assign]
    v._dispositions_map = lambda: {}  # type: ignore[method-assign]
    v._on_disposition_changed = lambda *a, **k: None  # type: ignore[method-assign]
    return v


class TestApproveGate:
    def test_gate_off_without_flag(self, view):
        view._sensitivity_answers = {}
        blocked, _msg = view._sensitivity_blocks()
        assert blocked is False

    def test_gate_blocks_incomplete(self, view):
        from engine.checks.base import CheckResult
        from engine.report import DatasetReport

        view._ruleset = {"requires_sensitivity": True}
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
        blocked, msg = view._sensitivity_blocks()
        assert blocked is True
        assert "0 of 1" in msg

    def test_gate_fails_closed_when_dispositions_raise(self, view):
        """A corrupt dispositions store must block, not silently unblock (dv-v6pz)."""
        import curation.applog as applog

        view._ruleset = {"requires_sensitivity": True}
        view._report = _report(
            [
                _row(
                    "sensitivity.human-participants",
                    "likely-yes",
                    82,
                    False,
                    "warning",
                )
            ]
        )

        def _corrupt():
            raise RuntimeError("dispositions store corrupt")

        view._dispositions_map = _corrupt
        applog.clear()
        try:
            blocked, msg = view._sensitivity_blocks()
            text = "\n".join(applog.lines())
        finally:
            applog.clear()
        assert blocked is True
        assert "0 of 1" in msg
        assert "sensitivity gate check failed" in text

    def test_gate_passes_complete(self, view):
        from curation.storage import finding_key
        from engine.checks.base import CheckResult
        from engine.report import DatasetReport

        view._ruleset = {"requires_sensitivity": True}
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
        key = finding_key("sensitivity.human-participants", "", "m")
        view._dispositions_map = lambda: {key: {"disposition": "checked-yes"}}
        blocked, _msg = view._sensitivity_blocks()
        assert blocked is False
