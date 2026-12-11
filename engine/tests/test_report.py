"""Tests for the report contract JSON round-trip."""

import json
from pathlib import Path

from engine.checks.base import CheckResult
from engine.report import DatasetReport, FileEntry
from engine.runner import run_report

_FIXTURE_EMAIL = "jane.doe@example.com"
_FIXTURE_SECRET = "ghp_" + "a" * 36


def test_report_roundtrip() -> None:
    report = DatasetReport(
        persistent_id="doi:10.5072/FK2/EXAMPLE",
        label="Example dataset",
        engine_version="0.1.0",
        dataset_checks=[
            CheckResult(
                check_id="inventory.extensions",
                level="info",
                passed=True,
                message="Inventory scanned",
                details={"files": 1},
            )
        ],
        files=[
            FileEntry(
                path="data/raw.csv",
                size_bytes=12345,
                mime_type="text/csv",
                checks=[
                    CheckResult(
                        check_id="format.csv.structure",
                        level="warning",
                        passed=False,
                        message="Mixed line endings",
                    )
                ],
            )
        ],
    )

    restored = DatasetReport.from_dict(report.to_dict())
    assert restored == report


def test_serialized_exports_contain_no_raw_pii_or_secrets(tmp_path: Path) -> None:
    staged = tmp_path / "staged"
    staged.mkdir()
    (staged / "people.csv").write_text(f"name,contact\nJane,{_FIXTURE_EMAIL}\n", encoding="utf-8")
    (staged / "config.py").write_text(f'token = "{_FIXTURE_SECRET}"\n', encoding="utf-8")

    report = run_report(staged, persistent_id="doi:10/x")
    by_id = {
        c.check_id: c
        for f in report.files
        for c in f.checks
        if "pii" in c.check_id or "secrets" in c.check_id
    }
    # Verdicts/counts/labels unchanged by redaction.
    pii = by_id["format.csv.pii"]
    assert pii.passed is False
    assert pii.level == "warning"
    assert pii.details["count"] == 1
    assert pii.details["types"] == {"intl_email": 1}
    secrets = by_id["format.secrets"]
    assert secrets.passed is False
    assert secrets.level == "warning"
    assert secrets.details["count"] >= 1
    assert secrets.details["findings"][0]["secret"] == "***"
    assert secrets.details["findings"][0]["length"] == len(_FIXTURE_SECRET)

    for text in (json.dumps(report.to_dict()), report.to_markdown()):
        assert _FIXTURE_EMAIL not in text
        assert _FIXTURE_SECRET not in text
        assert "***" in text


def test_legacy_report_payload_is_redacted_on_load() -> None:
    # A pre-redaction cached report (raw values on disk) must not re-leak
    # through JSON re-export, Markdown, or the in-memory details the UI
    # renders.
    payload = {
        "persistent_id": "doi:10/x",
        "label": "Legacy",
        "engine_version": "0",
        "timestamp": "2026-01-01T00:00:00+00:00",
        "dataset_checks": [],
        "files": [
            {
                "path": "people.csv",
                "size_bytes": 10,
                "mime_type": "text/csv",
                "checks": [
                    {
                        "check_id": "format.csv.pii",
                        "level": "warning",
                        "passed": False,
                        "message": "people.csv: 1 possible PII value(s)",
                        "details": {
                            "count": 1,
                            "types": {"intl_email": 1},
                            "samples": [{"type": "intl_email", "value": _FIXTURE_EMAIL}],
                            "samples_listed": 1,
                        },
                    },
                    {
                        "check_id": "format.secrets",
                        "level": "warning",
                        "passed": False,
                        "message": "config.py: 1 potential secret(s)",
                        "details": {
                            "count": 1,
                            "findings_listed": 1,
                            "findings": [
                                {
                                    "rule_id": "github-pat",
                                    "description": "GitHub PAT",
                                    "severity": "high",
                                    "line": 1,
                                    "secret": _FIXTURE_SECRET,
                                }
                            ],
                        },
                    },
                ],
            }
        ],
    }
    report = DatasetReport.from_dict(payload)
    checks = report.files[0].checks
    assert checks[0].details["samples"] == [
        {"type": "intl_email", "value": "***", "length": len(_FIXTURE_EMAIL)}
    ]
    assert checks[1].details["findings"][0]["secret"] == "***"
    assert checks[1].details["findings"][0]["length"] == len(_FIXTURE_SECRET)
    assert checks[1].details["findings"][0]["line"] == 1
    for text in (json.dumps(report.to_dict()), report.to_markdown()):
        assert _FIXTURE_EMAIL not in text
        assert _FIXTURE_SECRET not in text
