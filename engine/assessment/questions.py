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
    BAND_INCOMPLETE,
    BAND_LIKELY_NO,
    BAND_MAYBE,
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

# Q2 no-signal score is 0 (Likely no) but never a determination.
Q2_NO_SIGNAL = 0

# Q5 small-cell counting is not checked: a k<5 cell count needs per-cell
# frequencies of quasi-identifier combinations, and none reach the engine —
# variable metadata carries labels and types only, and the tabular scan
# keeps a bounded sample, not cell counts. Q5 says so explicitly instead
# of inventing an absent signal.
SMALL_CELL_NOT_CHECKED = (
    "small-cell (k<5) counting is not checked: no per-cell frequencies "
    "reach the engine (variable metadata carries labels and types only)"
)

# Indicator label for the zero-weight small-cell evidence entry (single
# source so the scored and not-scanned branches cannot drift apart).
SMALL_CELL_EVIDENCE_INDICATOR = "small-cell (k<5) not checked"


def small_cell_evidence() -> dict[str, Any]:
    """Return a fresh zero-weight not-checked evidence entry for Q5."""
    return {"indicator": SMALL_CELL_EVIDENCE_INDICATOR, "source": "engine", "weight": 0}


#: Source kind for a path, used for the authority weighting.
_METADATA_SUFFIXES = (".json", ".xml", ".ddi")
_TABULAR_SUFFIXES = (".csv", ".tsv")


def _source_kind(path: str) -> str:
    """Metadata / tabular / docs for one source path."""
    lowered = path.lower()
    if lowered.endswith(_METADATA_SUFFIXES):
        return "metadata"
    if lowered.endswith(_TABULAR_SUFFIXES):
        return "tabular"
    return "docs"


def _not_scanned(reason: str, evidence: list[dict[str, Any]] | None = None) -> Assessment:
    return Assessment(
        score=0,
        band=BAND_NOT_SCANNED,
        basis=0,
        rationale=reason,
        evidence=list(evidence) if evidence is not None else [],
    )


def _corroboration(evidence: DatasetEvidence) -> tuple[list[Signal], bool, bool]:
    """Return (Q1 corroboration signals, q2_present, q4_present).

    Q2/Q4 indicators are computed from the same scanned text Q1 already has;
    this does not call the Q2/Q4 evaluators (anti-circularity).
    """
    q2_present = False
    q4_present = False
    signals: list[Signal] = []
    for path, text in evidence.text_sources():
        kind = _source_kind(path)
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
    for path, text in evidence.text_sources():
        scanned.append(path)
        kind = _source_kind(path)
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
    for path, text in evidence.text_sources():
        scanned.append(path)
        kind = _source_kind(path)
        signals.extend(q2_signals(text, source=path, source_kind=kind))
    if not scanned:
        return _not_scanned("no documentation sources to scan")
    note = f"{len(scanned)} documentation file(s)"
    return score_signals(signals, scanned_note=note)


def eval_restricted_terms(context: dict[str, Any] | None = None) -> Assessment:
    """Q3a. Three deterministic outcomes, none of them a score band (dv-be01).

    * no restricted files -> Complete (a pass);
    * restricted files with custom terms of access -> Review, a warning
      that asks the curator to read the terms;
    * restricted files without custom terms -> ``incomplete``, which
      blocks sign-off until terms are recorded.

    The decision reads the files' ``restricted`` flags, the version's
    ``fileAccessRequest`` and its ``termsOfAccess``. The file list itself
    is reported by ``inventory.restricted_files``; embargoed files are a
    separate question (``sensitivity.embargoed-files``).
    """
    from engine.checks.access_check import (
        collect_restrictions,
        dataset_restricted,
        file_access_request,
        terms_of_access,
    )

    context = context or {}
    inventory = context.get("inventory")
    if not isinstance(inventory, list):
        return _not_scanned("inventory not loaded")
    restricted, _embargoed = collect_restrictions(inventory)
    metadata = context.get("metadata")
    terms = terms_of_access(metadata)
    requests = file_access_request(metadata)
    flagged = dataset_restricted(metadata)
    evidence: list[dict[str, Any]] = [
        {"indicator": "restricted files", "source": f"{len(restricted)} file(s)", "weight": 0},
        {
            "indicator": "fileAccessRequest",
            "source": "true" if requests else "false",
            "weight": 0,
        },
    ]
    if flagged:
        evidence.append({"indicator": "dataset restricted", "source": "metadata", "weight": 0})
    if not restricted and not flagged:
        return Assessment(
            score=0,
            band=BAND_LIKELY_NO,
            basis=100,
            rationale="No restricted files: no terms of access are required.",
            evidence=evidence,
        )
    if terms:
        return Assessment(
            score=50,
            band=BAND_MAYBE,
            basis=100,
            rationale=(
                "Restricted files with custom terms of access: review the terms "
                "and confirm they cover the intended users."
            ),
            evidence=evidence,
        )
    return Assessment(
        score=0,
        band=BAND_INCOMPLETE,
        basis=100,
        rationale=(
            "Restricted files without custom terms of access: record the terms "
            "before the dataset can be approved."
        ),
        evidence=evidence,
    )


def _join_dates(dates: list[str], limit: int = 3) -> str:
    """Human list of embargo release dates, capped with a '+n more' tail."""
    shown = ", ".join(dates[:limit])
    if len(dates) > limit:
        shown += f" (+{len(dates) - limit} more)"
    return shown


def eval_embargoed_files(context: dict[str, Any] | None = None) -> Assessment:
    """Q3b. The embargoed twin of Q3a, reporting the release dates (dv-be01).

    * no embargoed files -> Complete (a pass);
    * embargoed files with custom terms of access -> Review, naming the
      release dates so the curator can see when each file unlocks;
    * embargoed files without custom terms -> ``incomplete``, which
      blocks sign-off until terms are recorded.

    The file list and its dates are reported by
    ``inventory.embargoed_files``; this question owns the terms policy.
    """
    from engine.checks.access_check import (
        collect_restrictions,
        dataset_restricted,
        file_access_request,
        terms_of_access,
    )

    context = context or {}
    inventory = context.get("inventory")
    if not isinstance(inventory, list):
        return _not_scanned("inventory not loaded")
    _restricted, embargoed = collect_restrictions(inventory)
    metadata = context.get("metadata")
    terms = terms_of_access(metadata)
    requests = file_access_request(metadata)
    flagged = dataset_restricted(metadata)
    dates = sorted({e["date"] for e in embargoed})
    evidence: list[dict[str, Any]] = [
        {"indicator": "embargoed files", "source": f"{len(embargoed)} file(s)", "weight": 0},
        {
            "indicator": "fileAccessRequest",
            "source": "true" if requests else "false",
            "weight": 0,
        },
    ]
    if flagged:
        evidence.append({"indicator": "dataset restricted", "source": "metadata", "weight": 0})
    if not embargoed:
        return Assessment(
            score=0,
            band=BAND_LIKELY_NO,
            basis=100,
            rationale="No embargoed files: no release dates to review.",
            evidence=evidence,
        )
    release = _join_dates(dates)
    if terms:
        return Assessment(
            score=50,
            band=BAND_MAYBE,
            basis=100,
            rationale=(
                f"{len(embargoed)} embargoed file(s) until {release} with custom "
                "terms of access: review the terms and confirm the release dates."
            ),
            evidence=evidence,
        )
    return Assessment(
        score=0,
        band=BAND_INCOMPLETE,
        basis=100,
        rationale=(
            f"{len(embargoed)} embargoed file(s) until {release} without custom "
            "terms of access: record the terms before the dataset can be approved."
        ),
        evidence=evidence,
    )


def eval_consent_reb(evidence: DatasetEvidence) -> Assessment:
    """Q4. Raised only when Q1 >= 40; phrase signals over scanned docs."""
    signals: list[Signal] = []
    scanned: list[str] = []
    for path, text in evidence.text_sources():
        scanned.append(path)
        kind = _source_kind(path)
        signals.extend(q4_signals(text, source=path, source_kind=kind))
    if not scanned:
        return _not_scanned("no documentation sources to scan")
    note = f"{len(scanned)} documentation file(s)"
    return score_signals(signals, scanned_note=note)


def eval_identifier_risk(
    evidence: DatasetEvidence, context: dict[str, Any] | None = None
) -> Assessment:
    """Q5. Raised only when Q1 >= 40; column + structural signals.

    Small-cell (k<5) counting is reported as not checked (see
    ``SMALL_CELL_NOT_CHECKED``) — it is never scored from a default boolean.
    """
    context = context or {}
    signals: list[Signal] = []
    for t in evidence.tabular:
        signals.extend(q5_column_signals(t.columns, source=t.path))
    pii_count = int(context.get("pii_finding_count") or 0)
    quasi = bool(context.get("quasi_identifier"))
    if pii_count or quasi:
        signals.extend(
            q5_structural_signals(
                pii_findings=pii_count,
                quasi_identifier=quasi,
                source="scan",
            )
        )
    if not evidence.tabular and not signals:
        return _not_scanned(
            f"no tabular sources or identifier findings to scan; {SMALL_CELL_NOT_CHECKED}",
            evidence=[small_cell_evidence()],
        )
    coverage = 1.0
    if evidence.tabular:
        coverage = min(coverage_for(t) for t in evidence.tabular)
    assessment = score_signals(
        signals, coverage=coverage, scanned_note=f"{len(evidence.tabular)} tabular file(s)"
    )
    # The not-checked signal rides the evidence and rationale so a curator
    # (and the exported record) sees that absence of a small-cell signal is
    # "not counted", never "no small cells".
    assessment.evidence.append(small_cell_evidence())
    assessment.rationale = f"{assessment.rationale} {SMALL_CELL_NOT_CHECKED.capitalize()}."
    return assessment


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
    q3b = eval_embargoed_files(context)
    raise_followups = q1.score >= RAISE_THRESHOLD
    out: dict[str, Any] = {
        "sensitivity.human-participants": {"assessment": q1, "raised": True},
        "sensitivity.indigenous-data": {"assessment": q2, "raised": True},
        "sensitivity.restricted-terms": {"assessment": q3, "raised": True},
        "sensitivity.embargoed-files": {"assessment": q3b, "raised": True},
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
