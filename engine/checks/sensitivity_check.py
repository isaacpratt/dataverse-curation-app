"""Dataset-level sensitivity & ethics assessments (dv-6z9t).

One dataset-scoped check owns six question IDs and always emits one result
per ID. A shared evidence scan (dv-6z9t.4) feeds six pure evaluators
(dv-6z9t.2); each result carries a 0-100 score, a fixed band, a 0-100 basis,
a rationale and an evidence list. Follow-ups (Q4/Q5) are raised only when Q1
scores 40 or more; when they are not raised they are emitted as internal skips
with ``band=None`` and the UI hides them.

Bands are fixed (plan §4): ``likely-no`` 0-39, ``maybe`` 40-74,
``likely-yes`` 75-100, plus ``not-scanned`` when no source could be read.

Q5's small-cell (k<5) signal is not checked (no per-cell frequencies reach
the engine); the identifier-risk result carries that explicitly in its
evidence, rationale and ``details["small_cell"]`` instead of a fabricated
absent signal. Every Q5 emission path — scored, not-scanned and hidden
follow-up — carries the same ``details["small_cell"]`` record via the
centralized ``_decorate_identifier_risk`` helper, so consumers never read
its absence as "counted, none found".
"""

from pathlib import Path
from typing import Any, ClassVar

from engine.assessment.evidence import scan
from engine.assessment.questions import (
    SMALL_CELL_EVIDENCE_INDICATOR,
    SMALL_CELL_NOT_CHECKED,
    evaluate_all,
    small_cell_evidence,
)
from engine.assessment.scoring import BAND_INCOMPLETE
from engine.checks.base import Check, CheckResult

# Question ids in evaluation order. Q1 is scored first; Q4/Q5 are conditional.
HUMAN_PARTICIPANTS = "sensitivity.human-participants"
INDIGENOUS_DATA = "sensitivity.indigenous-data"
RESTRICTED_TERMS = "sensitivity.restricted-terms"
EMBARGOED_FILES = "sensitivity.embargoed-files"
CONSENT_REB = "sensitivity.consent-reb"
IDENTIFIER_RISK = "sensitivity.identifier-risk"

QUESTION_IDS: tuple[str, ...] = (
    HUMAN_PARTICIPANTS,
    INDIGENOUS_DATA,
    RESTRICTED_TERMS,
    EMBARGOED_FILES,
    CONSENT_REB,
    IDENTIFIER_RISK,
)

# Follow-ups raised only when Q1 appears to be yes (score >= 40).
CONDITIONAL_IDS: frozenset[str] = frozenset({CONSENT_REB, IDENTIFIER_RISK})

# Q1 score at or above which the follow-ups are raised (plan §4).
RAISE_THRESHOLD = 40

# Fixed bands (plan §4). ``not-scanned`` is not a score band.
BAND_LIKELY_NO = "likely-no"
BAND_MAYBE = "maybe"
BAND_LIKELY_YES = "likely-yes"
BAND_NOT_SCANNED = "not-scanned"


def _small_cell_record() -> dict[str, Any]:
    """Return the single not-checked small-cell record shape for every Q5 path."""
    return {"checked": False, "reason": SMALL_CELL_NOT_CHECKED}


def _decorate_identifier_risk(details: dict[str, Any]) -> dict[str, Any]:
    """Attach the Q5 small-cell record (and evidence entry) to ``details``.

    Centralized so scored, not-scanned and hidden-follow-up branches cannot
    drift: every identifier-risk result carries ``details["small_cell"]``
    with the same shape, plus the zero-weight evidence entry when an
    evidence list is present (or created here for the hidden skip).
    Idempotent for the evidence entry — the scored assessment already
    carries it.
    """
    details["small_cell"] = _small_cell_record()
    evidence = details.setdefault("evidence", [])
    if not any(
        isinstance(entry, dict) and entry.get("indicator") == SMALL_CELL_EVIDENCE_INDICATOR
        for entry in evidence
    ):
        evidence.append(small_cell_evidence())
    return details


def _skipped_follow_up(check_id: str) -> CheckResult:
    """Return an internal skip for a follow-up that is not raised (hidden in the UI)."""
    details: dict[str, Any] = {"skipped": True, "reason": f"Q1 below {RAISE_THRESHOLD}"}
    if check_id == IDENTIFIER_RISK:
        _decorate_identifier_risk(details)
    return CheckResult(
        check_id=check_id,
        level="warning",
        passed=True,
        message="Not raised — Q1 did not appear to involve human participants",
        details=details,
    )


def _result(check_id: str, assessment: Any, message: str) -> CheckResult:
    """Build a scored CheckResult from an Assessment.

    ``incomplete`` is a structural state, not a score band (dv-be01): it fails
    at error level so sign-off stays blocked until the missing terms exist.
    """
    band = assessment.band
    if band == BAND_INCOMPLETE:
        level, passed = "error", False
    elif band == BAND_LIKELY_NO:
        level, passed = "info", True
    else:
        level, passed = "warning", False
    return CheckResult(
        check_id=check_id,
        level=level,
        passed=passed,
        message=message,
        details={"evidence": assessment.evidence},
        rationale=assessment.rationale,
        score=assessment.score,
        band=band,
        basis=assessment.basis,
    )


def result_message(result: CheckResult) -> str:
    """Return the stable message a result is keyed by (matches the row's key).

    The disposition key is ``finding_key(check_id, "", message)``; using the
    same helper in the UI and the gate keeps the key stable across re-runs.
    """
    return str(getattr(result, "message", "") or "")


class SensitivityCheck(Check):
    """Sensitivity & ethics assessments — six questions (dataset-level)."""

    check_id = "sensitivity.questions"
    scope: ClassVar[str] = "dataset"
    extensions: ClassVar[set[str]] = set()

    def run(self, files: list[Path]) -> list[CheckResult]:
        return self.run_dataset(files, None)

    def run_dataset(
        self, files: list[Path], context: dict[str, Any] | None = None
    ) -> list[CheckResult]:
        evidence = scan(list(files))
        outcomes = evaluate_all(evidence, context or {})

        results: list[CheckResult] = []
        for qid in QUESTION_IDS:
            entry = outcomes[qid]
            if not entry["raised"]:
                results.append(_skipped_follow_up(qid))
                continue
            assessment = entry["assessment"]
            if assessment.band == BAND_NOT_SCANNED:
                details: dict[str, Any] = {"skipped": True, "reason": assessment.rationale}
                if qid == IDENTIFIER_RISK:
                    # Carry the assessment evidence (incl. the zero-weight
                    # small-cell entry) instead of dropping it, then attach
                    # the shared not-checked record.
                    details["evidence"] = list(assessment.evidence)
                    _decorate_identifier_risk(details)
                results.append(
                    CheckResult(
                        check_id=qid,
                        level="warning",
                        passed=False,
                        message=assessment.rationale,
                        details=details,
                        band=BAND_NOT_SCANNED,
                    )
                )
                continue
            result = _result(qid, assessment, assessment.rationale)
            if qid == IDENTIFIER_RISK:
                _decorate_identifier_risk(result.details)
            results.append(result)
        return results
