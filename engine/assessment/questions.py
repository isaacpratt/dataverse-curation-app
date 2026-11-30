"""The five sensitivity evaluators (dv-6z9t.2).

Pure functions over the shared ``DatasetEvidence``: no Qt, no I/O. Q1 is
scored first and may read Q2/Q4 indicators as corroboration (+10/+15) without
calling the Q4 evaluator; Q2/Q3 are always evaluated; Q4/Q5 are raised only
when Q1 scores 40 or more. Q4/Q5 signals never feed back into Q1.
"""

from __future__ import annotations

from typing import Any

from engine.assessment.evidence import DatasetEvidence, coverage_for
from engine.assessment.scoring import (
    BAND_NOT_SCANNED,
    Assessment,
    Signal,
    q1_signals,
    q2_signals,
    q4_signals,
    q5_column_signals,
    q5_structural_signals,
    score_signals,
)

# Corroboration weights Q1 reads from Q2/Q4 indicators (plan §3).
Q1_CORROBORATION_Q2 = 10
Q1_CORROBORATION_Q3 = 5
Q1_CORROBORATION_Q4 = 15

# Q1 score at or above which Q4/Q5 are raised.
RAISE_THRESHOLD = 40

# Q3 structural weights (plan §5).
Q3_NO_RESTRICTED = 60
Q3_RESTRICTED_WITH_TERMS = 50
Q3_RESTRICTED_NO_TERMS = -20

# Q2 no-signal score is 0 (Likely no) but never a determination.
Q2_NO_SIGNAL = 0


def _not_scanned(reason: str) -> Assessment:
    return Assessment(
        score=0,
        band=BAND_NOT_SCANNED,
        basis=0,
        rationale=reason,
        evidence=[],
    )


def _corroboration(evidence: DatasetEvidence) -> tuple[list[Signal], bool, bool]:
    """Return (Q1 corroboration signals, q2_present, q4_present).

    Q2/Q4 indicators are computed from the same scanned text Q1 already has;
    this does not call the Q2/Q4 evaluators (anti-circularity).
    """
    q2_present = False
    q4_present = False
    signals: list[Signal] = []
    for path, text in evidence.doc_text():
        kind = "metadata" if path.endswith((".json", ".xml", ".ddi")) else "docs"
        if q2_signals(text, source=path, source_kind=kind):
            q2_present = True
        if q4_signals(text, source=path, source_kind=kind):
            q4_present = True
    if q2_present:
        signals.append(
            Signal("Indigenous-data indicator", "corroboration", Q1_CORROBORATION_Q2, "docs")
        )
    if q4_present:
        signals.append(
            Signal("REB/consent indicator", "corroboration", Q1_CORROBORATION_Q4, "docs")
        )
    return signals, q2_present, q4_present


def eval_human_participants(
    evidence: DatasetEvidence, context: dict[str, Any] | None = None
) -> tuple[Assessment, bool, bool]:
    """Q1. Returns (assessment, q2_present, q4_present) for conditional raising."""
    context = context or {}
    signals: list[Signal] = []
    scanned: list[str] = []
    for path, text in evidence.doc_text():
        scanned.append(path)
        kind = "metadata" if path.endswith((".json", ".xml", ".ddi")) else "docs"
        signals.extend(q1_signals(text, source=path, source_kind=kind))

    # PII density from the report's existing findings (count only).
    pii_count = int(context.get("pii_finding_count") or 0)
    if pii_count > 0:
        signals.append(Signal("piigex/CA finding", "report", 17, "metadata"))

    corroboration, q2_present, q4_present = _corroboration(evidence)
    signals.extend(corroboration)

    # Q3 restricted-files indicator corroborates Q1 (+5).
    from engine.checks.access_check import collect_restrictions

    inventory = context.get("inventory")
    if isinstance(inventory, list):
        restricted, _embargoed = collect_restrictions(inventory)
        if restricted:
            signals.append(Signal("restricted files", "inventory", Q1_CORROBORATION_Q3, "metadata"))

    if not scanned and not evidence.tabular and not evidence.unreadable:
        return _not_scanned("no documentation or tabular sources to scan"), q2_present, q4_present

    coverage = 1.0
    if evidence.tabular:
        coverage = min(coverage_for(t) for t in evidence.tabular)
    note = f"{len(scanned)} documentation file(s)"
    assessment = score_signals(signals, coverage=coverage, scanned_note=note)
    return assessment, q2_present, q4_present


def eval_indigenous_data(evidence: DatasetEvidence) -> Assessment:
    """Q2. Always evaluated; absence is 0 Likely no, never a determination."""
    signals: list[Signal] = []
    scanned: list[str] = []
    for path, text in evidence.doc_text():
        scanned.append(path)
        kind = "metadata" if path.endswith((".json", ".xml", ".ddi")) else "docs"
        signals.extend(q2_signals(text, source=path, source_kind=kind))
    if not scanned:
        return _not_scanned("no documentation sources to scan")
    note = f"{len(scanned)} documentation file(s)"
    return score_signals(signals, scanned_note=note)


def eval_restricted_terms(context: dict[str, Any] | None = None) -> Assessment:
    """Q3. Structural from inventory + termsOfAccess; no inventory = not scanned."""
    from engine.checks.access_check import collect_restrictions, terms_of_access

    context = context or {}
    inventory = context.get("inventory")
    if not isinstance(inventory, list):
        return _not_scanned("inventory not loaded")
    restricted, _embargoed = collect_restrictions(inventory)
    terms = terms_of_access(context.get("metadata"))
    if not restricted:
        return score_signals(
            [Signal("no restricted files", "inventory", Q3_NO_RESTRICTED, "metadata")]
        )
    if terms:
        return score_signals(
            [
                Signal(
                    "restricted files with terms", "inventory", Q3_RESTRICTED_WITH_TERMS, "metadata"
                )
            ]
        )
    return score_signals(
        [Signal("restricted files without terms", "inventory", Q3_RESTRICTED_NO_TERMS, "metadata")]
    )


def eval_consent_reb(evidence: DatasetEvidence) -> Assessment:
    """Q4. Raised only when Q1 >= 40; phrase signals over scanned docs."""
    signals: list[Signal] = []
    scanned: list[str] = []
    for path, text in evidence.doc_text():
        scanned.append(path)
        kind = "metadata" if path.endswith((".json", ".xml", ".ddi")) else "docs"
        signals.extend(q4_signals(text, source=path, source_kind=kind))
    if not scanned:
        return _not_scanned("no documentation sources to scan")
    note = f"{len(scanned)} documentation file(s)"
    return score_signals(signals, scanned_note=note)


def eval_identifier_risk(
    evidence: DatasetEvidence, context: dict[str, Any] | None = None
) -> Assessment:
    """Q5. Raised only when Q1 >= 40; column + structural signals."""
    context = context or {}
    signals: list[Signal] = []
    for t in evidence.tabular:
        signals.extend(q5_column_signals(t.columns, source=t.path))
    pii_count = int(context.get("pii_finding_count") or 0)
    quasi = bool(context.get("quasi_identifier"))
    small_cell = bool(context.get("small_cell"))
    if pii_count or quasi or small_cell:
        signals.extend(
            q5_structural_signals(
                pii_findings=pii_count,
                quasi_identifier=quasi,
                small_cell=small_cell,
                source="scan",
            )
        )
    if not evidence.tabular and not signals:
        return _not_scanned("no tabular sources or identifier findings to scan")
    coverage = 1.0
    if evidence.tabular:
        coverage = min(coverage_for(t) for t in evidence.tabular)
    return score_signals(
        signals, coverage=coverage, scanned_note=f"{len(evidence.tabular)} tabular file(s)"
    )


def evaluate_all(
    evidence: DatasetEvidence, context: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Evaluate all five questions in order.

    Returns a dict keyed by question id with ``assessment`` and ``raised``
    (False for a hidden Q4/Q5). Q1 is always evaluated first.
    """
    context = context or {}
    q1, _q2_present, _q4_present = eval_human_participants(evidence, context)
    q2 = eval_indigenous_data(evidence)
    q3 = eval_restricted_terms(context)
    raise_followups = q1.score >= RAISE_THRESHOLD
    out: dict[str, Any] = {
        "sensitivity.human-participants": {"assessment": q1, "raised": True},
        "sensitivity.indigenous-data": {"assessment": q2, "raised": True},
        "sensitivity.restricted-terms": {"assessment": q3, "raised": True},
    }
    if raise_followups:
        out["sensitivity.consent-reb"] = {"assessment": eval_consent_reb(evidence), "raised": True}
        out["sensitivity.identifier-risk"] = {
            "assessment": eval_identifier_risk(evidence, context),
            "raised": True,
        }
    else:
        out["sensitivity.consent-reb"] = {"assessment": None, "raised": False}
        out["sensitivity.identifier-risk"] = {"assessment": None, "raised": False}
    return out
