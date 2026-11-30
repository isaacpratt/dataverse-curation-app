"""Sensitivity & ethics review helpers (dv-3c2, dv-6z9t).

The questionnaire UI and its answer store were replaced by the scored
dataset checks (``engine/checks/sensitivity_check.py``) and the disposition
sign-off (dv-6z9t). This module keeps only what the app still uses: the
ruleset flag and the storage-key read alias (REB migration, dv-6z9t.1).

Pure module: no Qt, no I/O.
"""

from __future__ import annotations

from typing import Any

# Storage-stable read aliases: a key written by an older build still loads
# under its current id. Read aliases only — saves write the current key.
# (consent-irb -> consent-reb when the wording moved to REB.)
KEY_ALIASES: dict[str, str] = {"consent-irb": "consent-reb"}

# Current question ids (storage/report contract).
QUESTION_IDS: tuple[str, ...] = (
    "human-subjects",
    "consent-reb",
    "identifiers",
    "indigenous-care",
    "restricted-terms",
)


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


def ruleset_requires(ruleset: dict[str, Any] | None) -> bool:
    """Whether a ruleset flags its collections as requiring this review."""
    try:
        return bool((ruleset or {}).get("requires_sensitivity") is True)
    except Exception:
        return False
