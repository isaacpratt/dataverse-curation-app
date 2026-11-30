"""Sensitivity helpers (dv-6z9t): key aliases, ruleset flag, storage round-trip."""

from curation.sensitivity import (
    KEY_ALIASES,
    QUESTION_IDS,
    normalize_answers,
    ruleset_requires,
)
from curation.storage import AppState


class TestSchema:
    def test_question_ids(self):
        assert QUESTION_IDS == (
            "human-subjects",
            "consent-reb",
            "identifiers",
            "indigenous-care",
            "restricted-terms",
        )
        assert KEY_ALIASES == {"consent-irb": "consent-reb"}


class TestRulesetFlag:
    def test_flag_semantics(self):
        assert ruleset_requires({"requires_sensitivity": True})
        assert not ruleset_requires({"requires_sensitivity": False})
        assert not ruleset_requires({})
        assert not ruleset_requires(None)


class TestStorage:
    def test_round_trip_and_reopen(self, tmp_path):
        st = AppState(tmp_path / "state.db")
        assert st.get_sensitivity_review("pid") is None
        answers = dict.fromkeys(QUESTION_IDS, "no")
        answers["human-subjects"] = "yes"
        st.set_sensitivity_review("pid", answers, note="checked with PI")
        got = st.get_sensitivity_review("pid")
        assert got is not None
        assert got["answers"]["human-subjects"] == "yes"
        assert got["note"] == "checked with PI"
        st.close()
        st2 = AppState(tmp_path / "state.db")
        got2 = st2.get_sensitivity_review("pid")
        assert got2 is not None
        assert got2["answers"]["identifiers"] == "no"
        st2.close()

    def test_upsert_replaces(self, tmp_path):
        st = AppState(tmp_path / "state.db")
        st.set_sensitivity_review("pid", {"human-subjects": "yes"})
        st.set_sensitivity_review("pid", {"identifiers": "no"})
        got = st.get_sensitivity_review("pid")
        assert got is not None
        assert got["answers"] == {"identifiers": "no"}
        st.close()

    def test_legacy_consent_irb_key_loads_as_consent_reb(self, tmp_path):
        assert normalize_answers({"consent-irb": "yes"}) == {"consent-reb": "yes"}
        assert normalize_answers({"consent-reb": "no"}) == {"consent-reb": "no"}
        assert normalize_answers({"consent-irb": "yes", "consent-reb": "no"}) == {
            "consent-reb": "no"
        }
        assert normalize_answers({"legacy-key": "yes"}) == {}

        st = AppState(tmp_path / "state.db")
        st.set_sensitivity_review("pid", {"consent-irb": "yes"})
        got = st.get_sensitivity_review("pid")
        assert got is not None
        assert got["answers"] == {"consent-reb": "yes"}
        st.close()
