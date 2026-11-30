"""Deterministic sensitivity scoring (dv-6z9t.5).

Covers bands, arithmetic, negatives, determinism, and the no-raw-value rule.
"""

from engine.assessment.scoring import (
    BAND_LIKELY_NO,
    BAND_LIKELY_YES,
    BAND_MAYBE,
    Signal,
    band_for,
    q1_signals,
    q2_signals,
    q4_signals,
    q5_column_signals,
    q5_structural_signals,
    score_signals,
)


class TestBandEdges:
    def test_edges(self):
        assert band_for(0) == BAND_LIKELY_NO
        assert band_for(39) == BAND_LIKELY_NO
        assert band_for(40) == BAND_MAYBE
        assert band_for(74) == BAND_MAYBE
        assert band_for(75) == BAND_LIKELY_YES
        assert band_for(100) == BAND_LIKELY_YES


class TestArithmetic:
    def test_zero_signals_is_likely_no(self):
        a = score_signals([], scanned_note="3 documentation files")
        assert a.score == 0
        assert a.band == BAND_LIKELY_NO
        assert "no matching indicator" in a.rationale

    def test_single_strong_signal_55(self):
        a = score_signals([Signal("Indigenous term", "metadata", 55, "metadata")])
        assert a.score == 55
        assert a.band == BAND_MAYBE
        assert a.basis == 100

    def test_four_source_sum_82(self):
        signals = [
            Signal("description", "metadata", 30, "metadata"),
            Signal("readme", "README.txt", 20, "docs"),
            Signal("variables", "ddi", 15, "metadata"),
            Signal("pii", "scan", 17, "metadata"),
        ]
        a = score_signals(signals)
        assert a.score == 82
        assert a.band == BAND_LIKELY_YES

    def test_coverage_10_percent(self):
        a = score_signals([Signal("description", "metadata", 30, "metadata")], coverage=0.10)
        assert a.score == 3
        assert a.band == BAND_LIKELY_NO
        assert a.basis == 10

    def test_authority_090(self):
        a = score_signals([Signal("REB approval phrase", "README.txt", 55, "docs")])
        assert a.score == 55
        assert a.basis == 90

    def test_negative_moves_band_down(self):
        signals = [
            Signal("human-participants phrase", "metadata", 30, "metadata"),
            Signal("synthetic/aggregate phrase", "metadata", -20, "metadata"),
        ]
        a = score_signals(signals)
        assert a.score == 10
        assert a.band == BAND_LIKELY_NO


class TestDeterminism:
    def test_same_signals_same_assessment(self):
        signals = [Signal("x", "README.txt", 20, "docs")]
        a1 = score_signals(signals)
        a2 = score_signals(signals)
        assert (a1.score, a1.band, a1.basis, a1.rationale) == (
            a2.score,
            a2.band,
            a2.basis,
            a2.rationale,
        )

    def test_no_raw_value_in_evidence(self):
        # A phrase that looks like PII must never appear in evidence.
        signals = q1_signals(
            "Contact jane.doe@example.com about the interview", source="README.txt"
        )
        a = score_signals(signals)
        blob = str(a.evidence)
        assert "jane.doe@example.com" not in blob
        assert all("weight" in e and "source" in e and "indicator" in e for e in a.evidence)


class TestPhraseSignals:
    def test_q1_positive_and_negative(self):
        pos = q1_signals("We recorded interviews with patients", source="README.txt")
        assert any(s.weight == 30 for s in pos)
        neg = q1_signals("This is synthetic data only", source="README.txt")
        assert any(s.weight == -20 for s in neg)

    def test_q2_and_q4(self):
        q2 = q2_signals("Data from First Nations communities", source="metadata")
        assert any(s.weight == 55 for s in q2)
        q4 = q4_signals("REB approved, protocol #2026-1", source="README.txt")
        assert any(s.weight == 55 for s in q4)
        legacy = q4_signals("IRB approval on file", source="README.txt")
        assert any(s.weight == 35 for s in legacy)

    def test_q5_columns_and_structural(self):
        cols = q5_column_signals(["email", "age", "postal_code"], source="ddi")
        assert any(s.weight == 40 for s in cols)
        struct = q5_structural_signals(
            pii_findings=2, quasi_identifier=True, small_cell=False, source="scan"
        )
        assert any(s.weight == 60 for s in struct)
        assert any(s.weight == 25 for s in struct)
