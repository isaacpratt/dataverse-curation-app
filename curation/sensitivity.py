"""Structured sensitivity & ethics review (dv-3c2).

A short per-dataset questionnaire records the human judgments no regex
can make — the automated PII/secret scans catch patterns; a curator
decides what they mean. Answers persist per dataset in state.db and,
when the active ruleset carries ``"requires_sensitivity": true``, an
incomplete review blocks committing an Approve decision.

Pure module: no Qt, no I/O. storage.py owns persistence; the Response
page renders the questions.
"""

from __future__ import annotations

from typing import Any

# Answer tokens (storage-stable).
UNANSWERED = ""
YES = "yes"
NO = "no"

ANSWER_TOKENS = (UNANSWERED, YES, NO)

# The questionnaire. Prompts/help are curator-facing copy; this module is
# outside ui/ so the string-catalogue guard does not scan it (same as
# response_draft.py). Each question is a judgment call — suggestions only
# prefill what the machine can actually know.
#
# Wording and ids follow the condensed, conditional set in
# .lavish/dataset-ethics-checks-plan.html §3 (2026-11-26). Canadian
# terminology: REB (Research Ethics Board), never IRB in user-facing copy.
# "IRB" survives only as a search keyword in the Q4 lexicon (child 3).
QUESTIONS: tuple[dict[str, str], ...] = (
    {
        "id": "human-subjects",
        "prompt": "Does the dataset contain information about human participants?",
        "help": "Trial data, survey responses, interview transcripts, "
        "health records — anything about identifiable people.",
        "type": "yes-no",
    },
    {
        "id": "consent-reb",
        "prompt": "Does the dataset contain or reference consent / REB ethics approval documentation?",
        "help": "A dataset description, README, or terms statement covering "
        "consent and REB (Research Ethics Board) approval for the "
        "human-participants data.",
        "type": "yes-no",
    },
    {
        "id": "identifiers",
        "prompt": "Does the dataset contain any direct-identifiers or small-cell risk?",
        "help": "Judgment beyond the automated scan: rare combinations, "
        "small populations, re-identification risk.",
        "type": "yes-no",
    },
    {
        "id": "indigenous-care",
        "prompt": "Do the dataset include information from or about Indigenous "
        "peoples, nations, or communities?",
        "help": "CARE principles: collective benefit, authority to control, "
        "responsibility, ethics — including data governance rights.",
        "type": "yes-no",
    },
    {
        "id": "restricted-terms",
        "prompt": "If there are any restricted files, are there terms of use "
        "that cover them?",
        "help": "Every restricted file should sit under the dataset's terms "
        "of access (the automated access check lists restricted files).",
        "type": "yes-no",
    },
)

QUESTION_IDS = tuple(q["id"] for q in QUESTIONS)

# Storage-stable aliases: a key written by an older build still loads under
# its current id. Read aliases only — saves always write the current key.
# (dv-6z9t.1: consent-irb -> consent-reb when the wording moved to REB.)
KEY_ALIASES: dict[str, str] = {"consent-irb": "consent-reb"}


def normalize_answers(answers: dict[str, Any] | None) -> dict[str, str]:
    """Return answers keyed by current question ids, applying read aliases.

    A stored ``consent-irb`` answer loads as ``consent-reb``; the current id
    wins if both are present. Non-question keys are dropped.
    """
    out: dict[str, str] = {}
    for key, value in (answers or {}).items():
        token = str(value or "")
        current = KEY_ALIASES.get(str(key), str(key))
        if current not in QUESTION_IDS:
            continue
        if current in out and str(key) != current:
            continue
        out[current] = token
    return out


def is_complete(answers: dict[str, str] | None) -> bool:
    """Return True when every question carries an explicit yes/no answer."""
    if not isinstance(answers, dict):
        return False
    return all(str(answers.get(qid) or "") in (YES, NO) for qid in QUESTION_IDS)


def answered_count(answers: dict[str, str] | None) -> int:
    """How many questions carry an explicit answer (for the log line)."""
    if not isinstance(answers, dict):
        return 0
    return sum(1 for qid in QUESTION_IDS if str(answers.get(qid) or "") in (YES, NO))


def _pii_findings(report: Any) -> list[Any]:
    """Failed PII-flavored check results from a report (never raises)."""
    out: list[Any] = []
    try:
        entries = list(getattr(report, "dataset_checks", None) or []) + [
            c
            for f in list(getattr(report, "files", None) or [])
            for c in list(getattr(f, "checks", None) or [])
        ]
        for c in entries:
            cid = str(getattr(c, "check_id", "") or "")
            if "pii" in cid.lower() and not getattr(c, "passed", True):
                out.append(c)
    except Exception:
        return []
    return out


def _restricted_paths(inventory: list[dict[str, Any]] | None) -> list[str]:
    out: list[str] = []
    try:
        for entry in inventory or []:
            if isinstance(entry, dict) and entry.get("restricted"):
                out.append(str(entry.get("path") or ""))
    except Exception:
        return []
    return out


def suggested_answers(
    report: Any = None, inventory: list[dict[str, Any]] | None = None
) -> dict[str, str | None]:
    """Machine-suggested answers, keyed by question id (None = human call).

    Only what the data can support is suggested, and only when the data is
    actually known: a None report means the PII scan has not run, so the
    direct-identifier question stays a human call; a None inventory means
    the access picture is unknown. The genuinely human questions (human
    subjects, consent, CARE) always stay unanswered.
    """
    pii_known = report is not None
    restricted_known = isinstance(inventory, list)
    pii = _pii_findings(report) if pii_known else []
    restricted = _restricted_paths(inventory) if restricted_known else []
    return {
        "human-subjects": None,
        "consent-reb": None,
        "identifiers": (NO if not pii else None) if pii_known else None,
        "indigenous-care": None,
        "restricted-terms": (YES if not restricted else None) if restricted_known else None,
    }


def ruleset_requires(ruleset: dict[str, Any] | None) -> bool:
    """Whether a ruleset flags its collections as requiring this review."""
    try:
        return bool((ruleset or {}).get("requires_sensitivity") is True)
    except Exception:
        return False
