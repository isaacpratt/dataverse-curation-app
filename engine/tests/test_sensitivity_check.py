"""Assessment fields and the sensitivity check skeleton (dv-6z9t.6).

Covers the CheckResult score/band/basis round-trip, the always-emit skeleton
(Q1-Q3 not-scanned, Q4/Q5 internal skips), and Markdown rendering of a scored
assessment.
"""

from engine.checks.base import CheckResult
from engine.checks.sensitivity_check import (
    BAND_NOT_SCANNED,
    CONDITIONAL_IDS,
    QUESTION_IDS,
    SensitivityCheck,
)
from engine.report import DatasetReport
from engine.report_md import render_markdown


class TestAssessmentFields:
    def test_fields_round_trip(self):
        result = CheckResult(
            "sensitivity.human-participants",
            "warning",
            False,
            "82/100 likely-yes",
            {"evidence": [{"indicator": "x", "source": "README.txt:1", "weight": 30}]},
            score=82,
            band="likely-yes",
            basis=100,
        )
        data = result.to_dict()
        assert data["score"] == 82
        assert data["band"] == "likely-yes"
        assert data["basis"] == 100
        again = CheckResult.from_dict(data)
        assert (again.score, again.band, again.basis) == (82, "likely-yes", 100)

    def test_old_payload_defaults_to_none(self):
        result = CheckResult.from_dict(
            {"check_id": "format.csv.content", "level": "info", "passed": True, "message": "ok"}
        )
        assert result.score is None
        assert result.band is None
        assert result.basis is None

    def test_plain_payload_omits_fields(self):
        data = CheckResult("x", "info", True, "m").to_dict()
        assert "score" not in data
        assert "band" not in data
        assert "basis" not in data


class TestSkeleton:
    def test_emits_all_six_ids(self):
        results = SensitivityCheck().run_dataset([], {})
        assert {r.check_id for r in results} == set(QUESTION_IDS)

    def test_q1_to_q3b_not_scanned(self):
        results = {r.check_id: r for r in SensitivityCheck().run_dataset([], {})}
        for qid in (
            "sensitivity.human-participants",
            "sensitivity.indigenous-data",
            "sensitivity.restricted-terms",
            "sensitivity.embargoed-files",
        ):
            assert results[qid].band == BAND_NOT_SCANNED
            assert results[qid].score is None
            assert results[qid].details.get("skipped") is True

    def test_q4_q5_are_internal_skips(self):
        results = {r.check_id: r for r in SensitivityCheck().run_dataset([], {})}
        for qid in CONDITIONAL_IDS:
            assert results[qid].band is None
            assert results[qid].details.get("skipped") is True
            assert "Q1" in results[qid].details.get("reason", "")


class TestMarkdown:
    def test_score_badge_and_detail_render(self):
        report = DatasetReport(
            persistent_id="p",
            label="l",
            engine_version="t",
            dataset_checks=[
                CheckResult(
                    "sensitivity.human-participants",
                    "warning",
                    False,
                    "4 indicators",
                    score=82,
                    band="likely-yes",
                    basis=100,
                )
            ],
        )
        md = render_markdown(report)
        assert "Score" in md
        assert "82/100" in md
        assert "likely-yes" in md
        assert "Basis: 100%" in md
