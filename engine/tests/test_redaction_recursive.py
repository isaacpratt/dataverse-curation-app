"""Recursive redaction net and type-only crash messages (dv-hxc6).

The ``CheckResult.__post_init__`` safety net used to scrub only top-level
``details['samples']``/``['findings']``; nested values and prose fields
passed through. These tests pin the recursive walk and the type-only
crash messages.
"""

from pathlib import Path
from typing import Any

from engine.checks._util import run_per_file
from engine.checks.base import Check, CheckResult, redact_sensitive_details
from engine.runner import _safe_run

RAW_EMAIL = "jane.doe.fixture@example.invalid"
RAW_SECRET = "ghp_fixture0123456789abcdef0123456789"


def test_nested_samples_are_redacted_recursively() -> None:
    details: dict[str, Any] = {
        "count": 1,
        "groups": [
            {
                "label": "contacts",
                "samples": [{"type": "intl_email", "value": RAW_EMAIL}],
            }
        ],
    }
    cleaned = redact_sensitive_details(details)
    sample = cleaned["groups"][0]["samples"][0]
    assert sample["value"] == "***"
    assert sample["length"] == len(RAW_EMAIL)
    assert sample["type"] == "intl_email"
    # The producer's structure is not mutated.
    assert details["groups"][0]["samples"][0]["value"] == RAW_EMAIL


def test_nested_secret_findings_are_redacted_recursively() -> None:
    details = {"scan": {"findings": [{"rule_id": "aws-key", "secret": RAW_SECRET, "line": 4}]}}
    cleaned = redact_sensitive_details(details)
    finding = cleaned["scan"]["findings"][0]
    assert finding["secret"] == "***"
    assert finding["length"] == len(RAW_SECRET)
    assert finding["line"] == 4


def test_ordinary_value_payload_without_type_is_preserved() -> None:
    details = {"fields": [{"value": "ordinary producer data"}, {"value": 42}]}
    assert redact_sensitive_details(details) is details


def test_raw_value_is_scrubbed_from_prose_fields() -> None:
    result = CheckResult(
        check_id="format.csv.pii",
        level="warning",
        passed=False,
        message=f"found {RAW_EMAIL} in the file",
        rationale=f"{RAW_EMAIL} looks personal",
        remediation=f"remove {RAW_EMAIL}",
        details={"samples": [{"type": "intl_email", "value": RAW_EMAIL}]},
    )
    assert RAW_EMAIL not in result.message
    assert RAW_EMAIL not in result.rationale
    assert RAW_EMAIL not in result.remediation
    assert "***" in result.message
    assert result.details["samples"][0]["value"] == "***"


def test_crash_message_is_type_only_not_the_exception_text(tmp_path: Path) -> None:
    class _Boom(Check):
        check_id = "test.boom"
        extensions = frozenset({".txt"})
        scope = "file"

        def run(self, files: list[Path]) -> list[CheckResult]:
            raise RuntimeError(f"parsed {RAW_SECRET} badly")

    results = _safe_run(_Boom, [tmp_path / "a.txt"])
    assert results[0].message == "check crashed (RuntimeError)"
    assert RAW_SECRET not in results[0].message


def test_run_per_file_failure_message_is_type_only(tmp_path: Path) -> None:
    class _Boom(Check):
        check_id = "test.boom"
        extensions = frozenset({".txt"})
        scope = "file"

        def run(self, files: list[Path]) -> list[CheckResult]:
            return []

    def _handler(_path: Path) -> list[CheckResult]:
        raise ValueError(f"bad {RAW_SECRET}")

    results = run_per_file(_Boom(), [tmp_path / "a.txt"], _handler)
    assert results[0].message == "a.txt: inspection failed (ValueError)"
    assert RAW_SECRET not in results[0].message
