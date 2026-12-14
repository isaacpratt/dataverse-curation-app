"""Weighted lexicons and structural signals for the sensitivity questions.

The tables are data, not code: each entry is ``(weight, [phrase, ...])``.
Matching is case-insensitive and word-boundary aware, and each source
contributes a signal at most once (see ``scoring``). Weights are in score
points (plan §5). "IRB" appears only as a legacy Q4 synonym — never in
user-facing copy (dv-6z9t.1).
"""

from __future__ import annotations

# Q1 — human participants. Each source contributes at most one signal.
Q1_POSITIVE: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        30,
        (
            "human participant",
            "human participants",
            "research subject",
            "research subjects",
            "survey respondent",
            "survey respondents",
            "interview",
            "interviews",
            "focus group",
            "focus groups",
            "questionnaire",
            "questionnaires",
            "patient",
            "patients",
            "clinical trial",
            "clinical trials",
            "health record",
            "health records",
        ),
    ),
)
Q1_NEGATIVE: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        -20,
        (
            "synthetic data",
            "simulated participants",
            "simulated subjects",
            "no human participants",
        ),
    ),
    (
        -15,
        (
            "publicly available aggregate data",
            "secondary use of public statistics",
        ),
    ),
)

# Q2 — Indigenous peoples, nations and communities.
Q2_STRONG: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        55,
        (
            "indigenous",
            "first nations",
            "first nation",
            "inuit",
            "metis",
            "aboriginal",
        ),
    ),
)
Q2_DOCS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        35,
        (
            "indigenous",
            "first nations",
            "first nation",
            "inuit",
            "metis",
            "aboriginal",
        ),
    ),
)
Q2_GOVERNANCE: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        25,
        (
            "ocap",
            "care principles",
            "data sovereignty",
            "community agreement",
            "tribal",
            "band governance",
        ),
    ),
)

# Q4 — consent / REB documentation. "IRB" is a legacy search synonym only.
Q4_REB: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        55,
        (
            "reb approved",
            "research ethics board approval",
            "research ethics board",
            "ethics approval",
            "ethics board protocol",
        ),
    ),
)
Q4_CONSENT: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        40,
        (
            "informed consent",
            "consent form",
            "participant consent",
        ),
    ),
)
Q4_LEGACY_IRB: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        35,
        (
            "irb approval",
            "irb approved",
            "institutional review board",
        ),
    ),
)
Q4_PROTOCOL: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        30,
        (
            "protocol #",
            "protocol number",
            "ethics protocol",
        ),
    ),
)
Q4_WAIVED: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        20,
        (
            "ethics approval waived",
            "exempt review",
            "exempt from review",
        ),
    ),
)
Q4_NONE: tuple[tuple[int, tuple[str, ...]], ...] = (
    (
        -10,
        (
            "no consent",
            "no ethics approval",
            "consent not obtained",
        ),
    ),
)

# Q5 — direct identifiers (structural signals, not phrases). Small-cell
# (k<5) counting is not run: no per-cell frequencies reach the engine, so
# there is deliberately no small-cell weight (see questions.py).
Q5_PII_FINDING = 60
Q5_COLUMN_NAME = 40
Q5_QUASI_IDENTIFIER = 25

# Column-name fragments that suggest a direct identifier.
Q5_COLUMN_FRAGMENTS: tuple[str, ...] = (
    "name",
    "email",
    "phone",
    "sin",
    "health_card",
    "dob",
    "address",
)

# Authority by source kind (plan §4): structured metadata > docs > filename.
AUTHORITY_METADATA = 1.00
AUTHORITY_DOCS = 0.90
AUTHORITY_FILENAME = 0.75
