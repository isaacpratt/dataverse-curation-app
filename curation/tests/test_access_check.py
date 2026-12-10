"""Dataset-level access: restricted and embargoed files, reported separately.

Each fact has its own result ID; the terms-of-access policy belongs to the
separate ``sensitivity.restricted-terms`` assessment, so neither result
repeats the terms text.
"""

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


def test_restricted_and_embargoed_files_are_separate_results() -> None:
    results = AccessCheck().run_dataset([], {"inventory": _inventory(), "metadata": _metadata()})
    by_id = {r.check_id: r for r in results}
    assert set(by_id) == {"inventory.restricted_files", "inventory.embargoed_files"}

    restricted = by_id["inventory.restricted_files"]
    assert not restricted.passed
    assert restricted.level == "warning"
    assert "data/restricted.csv" in restricted.message
    assert "data/embargoed.csv" not in restricted.message
    assert restricted.details["count"] == 1

    embargoed = by_id["inventory.embargoed_files"]
    assert not embargoed.passed
    assert "data/restricted.csv (until 2027-06-01)" in embargoed.message
    assert "data/embargoed.csv (until 2028-01-15)" in embargoed.message
    assert embargoed.details["count"] == 2
    assert embargoed.details["dates"] == ["2027-06-01", "2028-01-15"]

    # Terms of access are evaluated once, by sensitivity.restricted-terms.
    assert "Contact the curator" not in restricted.message
    assert "Contact the curator" not in embargoed.message


def test_without_inventory_both_results_are_skipped() -> None:
    results = AccessCheck().run_dataset([], None)
    by_id = {r.check_id: r for r in results}
    assert set(by_id) == {"inventory.restricted_files", "inventory.embargoed_files"}
    assert all(r.passed for r in results)
    assert all(r.details.get("skipped") for r in results)


def test_clean_inventory_passes_both() -> None:
    results = AccessCheck().run_dataset([], {"inventory": [{"path": "data/open.csv"}]})
    by_id = {r.check_id: r for r in results}
    assert by_id["inventory.restricted_files"].passed
    assert by_id["inventory.embargoed_files"].passed
    assert "No restricted files" in by_id["inventory.restricted_files"].message
    assert "No embargoed files" in by_id["inventory.embargoed_files"].message


def test_run_report_wires_access_context() -> None:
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
    by_id = {c.check_id: c for c in report.dataset_checks}
    assert by_id["inventory.restricted_files"].details["count"] == 1
    assert by_id["inventory.embargoed_files"].details["count"] == 2
    assert by_id["inventory.restricted_files"].details["files"] == ["data/restricted.csv"]
    assert by_id["inventory.embargoed_files"].details["dates"] == [
        "2027-06-01",
        "2028-01-15",
    ]


def test_access_conditions_handler_keeps_terms_for_custom_rulesets() -> None:
    ok, value = access_conditions(_metadata(), _inventory())
    assert ok
    assert "restricted" in value
    assert "2027-06-01" in value
    assert "Contact the curator" in value


def test_default_ruleset_does_not_repeat_access_in_metadata() -> None:
    rs = rr.get_ruleset("mcmaster-default")
    assert not any(fr.get("handler") == "access_conditions" for fr in rs["field_rules"])


def test_response_draft_has_one_section_per_access_fact() -> None:
    from curation.response_draft import build_response
    from engine.report import DatasetReport

    results = AccessCheck().run_dataset([], {"inventory": _inventory(), "metadata": _metadata()})
    report = DatasetReport(
        persistent_id="doi:1", label="x", engine_version="t", dataset_checks=results
    )
    md, sections = build_response(rr.get_ruleset("mcmaster-default"), [], report)
    ids = [s["id"] for s in sections]
    assert sum("inventory.restricted_files" in i for i in ids) == 1
    assert sum("inventory.embargoed_files" in i for i in ids) == 1
    assert "2027-06-01" in md
    assert "2028-01-15" in md
