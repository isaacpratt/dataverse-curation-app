"""Sensitivity & ethics assessment: deterministic scoring (dv-6z9t).

Pure package: no Qt, no I/O. ``engine/assessment`` turns a shared evidence
object into the five question results; the dataset-scoped
``engine/checks/sensitivity_check.py`` owns the check ids and the report
contract.
"""

from engine.assessment.evidence import (
    DatasetEvidence,
    DocEvidence,
    TabularProfile,
    coverage_for,
    scan,
)
from engine.assessment.questions import evaluate_all
from engine.assessment.scoring import (
    Assessment,
    Signal,
    band_for,
    q1_signals,
    q2_signals,
    q4_signals,
    q5_column_signals,
    q5_structural_signals,
    score_signals,
)

__all__ = [
    "Assessment",
    "DatasetEvidence",
    "DocEvidence",
    "Signal",
    "TabularProfile",
    "band_for",
    "coverage_for",
    "evaluate_all",
    "q1_signals",
    "q2_signals",
    "q4_signals",
    "q5_column_signals",
    "q5_structural_signals",
    "scan",
    "score_signals",
]
