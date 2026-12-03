"""Dataset-level access: one result for restricted/embargoed files (dv-8nwr)."""

from typing import Any

import curation.review_rules as rr
from engine.checks.access_check import AccessCheck, access_conditions
from engine.runner import run_report


def _inventory() -> list[dict[str, Any]]:
    return [
        {"path": "data/open.csv"},
        {
            "path": "data/restricted.csv",
            "restricted": True,
            "embargo_date": "2027-06-01",
        },
        {"path": "data/embargoed.csv", "embargo_date": "2028-01-15"},
    ]


def _metadata(terms: str = "Contact the curator for access") -> dict[str, Any]:
    return {"latestVersion": {"termsOfAccess": {"value": terms}}}


def test_access_check_reports_restricted_and_embargoed_files_once() -> None:
    results = AccessCheck().run_dataset([], {"inventory": _inventory(), "metadata": _metadata()})
    assert len(results) == 1
    result = results[0]

    assert result.check_id == "inventory.access"
    assert not result.passed
    assert result.level == "warning"
    assert "data/restricted.csv" in result.message
    assert "data/restricted.csv (until 2027-06-01)" in result.message
    assert "data/embargoed.csv (until 2028-01-15)" in result.message
    assert result.details["restricted_count"] == 1
    assert result.details["embargoed_count"] == 2
    assert result.details["dates"] == ["2027-06-01", "2028-01-15"]
    # The terms policy is reported once by sensitivity.restricted-terms.
    assert "Contact the curator" not in result.message


def test_access_check_without_inventory_is_one_skipped_result() -> None:
    results = AccessCheck().run_dataset([], None)
    assert len(results) == 1
    assert results[0].check_id == "inventory.access"
    assert results[0].passed
    assert results[0].details.get("skipped")


def test_access_check_clean_inventory_passes() -> None:
    results = AccessCheck().run_dataset([], {"inventory": [{"path": "data/open.csv"}]})
    assert len(results) == 1
    assert results[0].passed
    assert "No restricted or embargoed files" in results[0].message


def test_run_report_wires_access_context_without_duplicate_ids() -> None:
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp)
        (staged / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        report = run_report(
            staged,
            inventory=_inventory(),
            metadata=_metadata(),
        )
    access = [c for c in report.dataset_checks if c.check_id.startswith("inventory.access")]
    assert len(access) == 1
    assert access[0].details["restricted_count"] == 1
    assert access[0].details["embargoed_count"] == 2
    assert not any(
        c.check_id in {"inventory.restricted_files", "inventory.embargoed_files"}
        for c in report.dataset_checks
    )


def test_access_conditions_handler_keeps_terms_for_custom_rulesets() -> None:
    ok, value = access_conditions(_metadata(), _inventory())
    assert ok
    assert "restricted" in value
    assert "2027-06-01" in value
    assert "Contact the curator" in value


def test_default_ruleset_does_not_repeat_access_in_metadata() -> None:
    rs = rr.get_ruleset("mcmaster-default")
    assert not any(fr.get("handler") == "access_conditions" for fr in rs["field_rules"])


def test_response_draft_uses_one_access_section() -> None:
    from curation.response_draft import build_response
    from engine.report import DatasetReport

    results = AccessCheck().run_dataset([], {"inventory": _inventory(), "metadata": _metadata()})
    report = DatasetReport(
        persistent_id="doi:1", label="x", engine_version="t", dataset_checks=results
    )
    md, sections = build_response(rr.get_ruleset("mcmaster-default"), [], report)
    ids = [s["id"] for s in sections]
    assert sum("inventory.access" in i for i in ids) == 1
    assert not any("inventory.restricted_files" in i for i in ids)
    assert not any("inventory.embargoed_files" in i for i in ids)
    assert "2027-06-01" in md
    assert "2028-01-15" in md
