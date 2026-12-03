"""The five sensitivity evaluators and conditional raising (dv-6z9t.2).

Uses curated fixtures under ``engine/tests/fixtures/sensitivity/`` plus inline
staged dirs. No evaluator imports Qt or performs I/O beyond the scan.
"""

from pathlib import Path

from engine.assessment.evidence import scan
from engine.assessment.questions import RAISE_THRESHOLD, evaluate_all
from engine.checks.sensitivity_check import SensitivityCheck

FIX = Path(__file__).parent / "fixtures" / "sensitivity"


def _write(tmp_path: Path, name: str, text: str) -> Path:
    d = tmp_path / name
    d.mkdir()
    (d / "README.md").write_text(text, encoding="utf-8")
    return d


class TestRaising:
    def test_q1_below_threshold_hides_followups(self, tmp_path):
        d = _write(tmp_path, "clean", "# clean\npublic statistics only\n")
        out = evaluate_all(scan([d / "README.md"]))
        assert out["sensitivity.human-participants"]["assessment"].score < RAISE_THRESHOLD
        assert out["sensitivity.consent-reb"]["raised"] is False
        assert out["sensitivity.identifier-risk"]["raised"] is False

    def test_q1_at_threshold_shows_followups(self, tmp_path):
        # Description (30) + README (20) = 50 -> follow-ups raised.
        d = tmp_path / "hp"
        d.mkdir()
        (d / "README.md").write_text("# study\ninterviews with patients\n", encoding="utf-8")
        (d / "description.json").write_text('{"d": "survey respondents"}', encoding="utf-8")
        out = evaluate_all(scan([d / "README.md", d / "description.json"]))
        assert out["sensitivity.human-participants"]["assessment"].score >= RAISE_THRESHOLD
        assert out["sensitivity.consent-reb"]["raised"] is True
        assert out["sensitivity.identifier-risk"]["raised"] is True


class TestCorroboration:
    def test_reb_phrase_raises_q1_without_q4(self, tmp_path):
        d = _write(tmp_path, "reb", "# study\nREB approved protocol #2026-1\n")
        out = evaluate_all(scan([d / "README.md"]))
        q1 = out["sensitivity.human-participants"]["assessment"]
        # +15 corroboration from the REB indicator.
        assert any(e["weight"] == 15 for e in q1.evidence)

    def test_q5_findings_do_not_change_q1(self, tmp_path):
        d = _write(tmp_path, "pii", "# study\n")
        base = evaluate_all(scan([d / "README.md"]), {"pii_finding_count": 0})
        with_pii = evaluate_all(scan([d / "README.md"]), {"pii_finding_count": 5})
        # Q1 uses PII density (+17) but Q5 findings alone do not feed back.
        assert (
            with_pii["sensitivity.human-participants"]["assessment"].score
            >= base["sensitivity.human-participants"]["assessment"].score
        )


class TestQ3:
    def test_no_restricted_is_complete(self):
        out = evaluate_all(scan([]), {"inventory": [{"path": "open.csv"}]})
        a = out["sensitivity.restricted-terms"]["assessment"]
        # No restricted files is a pass, not a score (dv-be01).
        assert a.band == "likely-no"
        assert "no terms of access are required" in a.rationale

    def test_restricted_with_terms_is_review(self):
        out = evaluate_all(
            scan([]),
            {
                "inventory": [{"path": "s.csv", "restricted": True}],
                "metadata": {"termsOfAccess": "see terms"},
            },
        )
        # Restricted files with custom terms: a warning to review them.
        assert out["sensitivity.restricted-terms"]["assessment"].band == "maybe"

    def test_restricted_without_terms_is_incomplete(self):
        out = evaluate_all(scan([]), {"inventory": [{"path": "s.csv", "restricted": True}]})
        # Restricted files with no custom terms block sign-off (dv-be01).
        assert out["sensitivity.restricted-terms"]["assessment"].band == "incomplete"

    def test_embargoed_files_do_not_change_the_restricted_question(self):
        out = evaluate_all(
            scan([]), {"inventory": [{"path": "s.csv", "embargo_date": "2027-06-01"}]}
        )
        # Embargoed files belong to their own question now.
        assert out["sensitivity.restricted-terms"]["assessment"].band == "likely-no"

    def test_dataset_level_restricted_flag_counts(self):
        out = evaluate_all(
            scan([]),
            {"inventory": [{"path": "open.csv"}], "metadata": {"restricted": True}},
        )
        assert out["sensitivity.restricted-terms"]["assessment"].band == "incomplete"


class TestQ3b:
    def test_no_embargoed_is_complete(self):
        out = evaluate_all(scan([]), {"inventory": [{"path": "open.csv"}]})
        a = out["sensitivity.embargoed-files"]["assessment"]
        assert a.band == "likely-no"
        assert "no release dates to review" in a.rationale

    def test_embargoed_with_terms_is_review_and_names_the_date(self):
        out = evaluate_all(
            scan([]),
            {
                "inventory": [{"path": "s.csv", "embargo_date": "2027-06-01"}],
                "metadata": {"termsOfAccess": "see terms"},
            },
        )
        a = out["sensitivity.embargoed-files"]["assessment"]
        assert a.band == "maybe"
        # The curator is told when the file unlocks.
        assert "2027-06-01" in a.rationale

    def test_embargoed_without_terms_is_incomplete_and_names_the_date(self):
        out = evaluate_all(
            scan([]),
            {
                "inventory": [
                    {"path": "a.csv", "embargo_date": "2027-06-01"},
                    {"path": "b.csv", "embargo_date": "2028-01-15"},
                ]
            },
        )
        a = out["sensitivity.embargoed-files"]["assessment"]
        assert a.band == "incomplete"
        assert "2027-06-01" in a.rationale
        assert "2028-01-15" in a.rationale

    def test_restricted_files_do_not_change_the_embargoed_question(self):
        out = evaluate_all(scan([]), {"inventory": [{"path": "s.csv", "restricted": True}]})
        assert out["sensitivity.embargoed-files"]["assessment"].band == "likely-no"

    def test_file_access_request_is_recorded(self):
        out = evaluate_all(
            scan([]),
            {
                "inventory": [{"path": "s.csv", "restricted": True}],
                "metadata": {"fileAccessRequest": True, "termsOfAccess": "ask us"},
            },
        )
        a = out["sensitivity.restricted-terms"]["assessment"]
        assert a.band == "maybe"
        assert any(e["indicator"] == "fileAccessRequest" for e in a.evidence)

    def test_no_inventory_is_not_scanned(self):
        out = evaluate_all(scan([]))
        assert out["sensitivity.restricted-terms"]["assessment"].band == "not-scanned"


class TestQ2:
    def test_governance_term_is_likely_no(self, tmp_path):
        d = _write(tmp_path, "gov", "# data\nOCAP principles apply\n")
        out = evaluate_all(scan([d / "README.md"]))
        # Q2 governance weight is 25 -> Likely no (0-39); a second source lifts it.
        assert out["sensitivity.indigenous-data"]["assessment"].band == "likely-no"

    def test_no_term_is_zero_likely_no(self, tmp_path):
        d = _write(tmp_path, "none", "# data\naggregate counts\n")
        out = evaluate_all(scan([d / "README.md"]))
        a = out["sensitivity.indigenous-data"]["assessment"]
        assert a.score == 0
        assert a.band == "likely-no"
        assert "no matching indicator" in a.rationale


class TestCheckEmits:
    def test_pii_count_raises_q5(self, tmp_path):
        """dv-8492: pii_finding_count in context fires Q5's +60 signal."""
        d = _write(tmp_path, "hp", "# study\ninterviews with patients\n")
        ctx = {"pii_finding_count": 3}
        out = evaluate_all(scan([d / "README.md"]), ctx)
        q1 = out["sensitivity.human-participants"]["assessment"]
        assert q1.score >= RAISE_THRESHOLD
        assert out["sensitivity.identifier-risk"]["raised"] is True
        q5 = out["sensitivity.identifier-risk"]["assessment"]
        assert any(e["weight"] == 60 for e in q5.evidence)

    def test_check_emits_six_ids(self, tmp_path):
        d = _write(tmp_path, "hp", "# study\ninterviews with patients\n")
        results = SensitivityCheck().run_dataset([d / "README.md"], {})
        assert {r.check_id for r in results} == {
            "sensitivity.human-participants",
            "sensitivity.indigenous-data",
            "sensitivity.restricted-terms",
            "sensitivity.embargoed-files",
            "sensitivity.consent-reb",
            "sensitivity.identifier-risk",
        }

    def test_hidden_followups_have_no_band(self, tmp_path):
        d = _write(tmp_path, "clean", "# clean\npublic statistics\n")
        results = {r.check_id: r for r in SensitivityCheck().run_dataset([d / "README.md"], {})}
        assert results["sensitivity.consent-reb"].band is None
        assert results["sensitivity.consent-reb"].details.get("skipped") is True
