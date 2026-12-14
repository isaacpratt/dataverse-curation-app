"""Sensitivity counting consistency (dv-vg2f, dv-5l03).

Not-scanned sensitivity rows are warning + passed=False + details.skipped.
``engine.status.classify`` (details.skipped first) is the single source of
truth: they classify Skipped, never count as findings on any surface, and
stay non-passing. Q5 small-cell counting is not checked — behavioural tests
below run SensitivityCheck on every emission path (scored, not-scanned,
hidden follow-up) and assert no produced report/evidence/details claims a
fabricated small-cell pass/yes/checked=true signal.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from engine.assessment.evidence import scan
from engine.assessment.questions import evaluate_all
from engine.checks._util import missing_library
from engine.checks.base import CheckResult
from engine.checks.sensitivity_check import SensitivityCheck
from engine.status import classify, finding_counts, summarize


def _not_scanned() -> CheckResult:
    return CheckResult(
        check_id="sensitivity.restricted-terms",
        level="warning",
        passed=False,
        message="inventory not loaded",
        details={"skipped": True, "reason": "inventory not loaded"},
        band="not-scanned",
    )


class TestCountingSingleSource:
    def test_not_scanned_classifies_skipped_and_stays_non_passing(self):
        result = _not_scanned()
        assert classify(result) == "skipped"
        assert result.passed is False  # never a pass

    def test_finding_counts_exclude_not_scanned(self):
        results = [
            CheckResult("format.csv.content", "info", True, "ok"),
            CheckResult("format.csv.pii", "warning", False, "2 emails"),
            CheckResult("inventory.zero_byte", "error", False, "1 empty"),
            _not_scanned(),
            missing_library("format.xlsx.openable", "openpyxl"),
        ]
        assert finding_counts(results) == (1, 2)
        summary = summarize(results)
        assert summary["skipped"] == 2
        assert summary["failed"] == 2
        assert summary["passed"] == 1

    def test_skipped_error_level_row_is_not_a_finding(self):
        # classify keys off details.skipped alone, whatever the level.
        row = CheckResult(
            "sensitivity.human-participants",
            "error",
            False,
            "n/a",
            details={"skipped": True, "reason": "n/a"},
        )
        assert finding_counts([row]) == (0, 0)


def _run_sensitivity(tmp_path: Path, files: dict[str, str], context: dict[str, Any] | None = None):
    ds = tmp_path / "ds"
    ds.mkdir(exist_ok=True)
    paths: list[Path] = []
    for name, text in files.items():
        path = ds / name
        path.write_text(text, encoding="utf-8")
        paths.append(path)
    return {r.check_id: r for r in SensitivityCheck().run_dataset(paths, context or {})}


def _walk_dicts(node: Any):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk_dicts(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk_dicts(item)


def _assert_no_fabricated_small_cell(result: CheckResult) -> None:
    """No surface of the result may claim small cells were counted/clear."""
    payload = result.to_dict()
    for mapping in _walk_dicts(payload):
        for key, value in mapping.items():
            if "small" in str(key).lower():
                # The only sanctioned small-cell key anywhere is the
                # not-checked record itself.
                assert key == "small_cell", f"unexpected small-cell key {key!r}"
                assert isinstance(value, dict)
                assert value.get("checked") is False
                assert "not checked" in str(value.get("reason", ""))
                assert "per-cell frequencies" in str(value.get("reason", ""))
                assert set(value) == {"checked", "reason"}
    evidence = payload["details"].get("evidence") or []
    for entry in evidence:
        indicator = str(entry.get("indicator", ""))
        if "small" in indicator.lower():
            assert indicator == "small-cell (k<5) not checked"
            assert entry.get("weight") == 0
    # Serialized text must never claim a checked/yes small-cell outcome.
    blob = json.dumps(payload).lower()
    assert '"checked": true' not in blob
    assert "small cell (k<5)" not in blob
    assert "small_cell_yes" not in blob


def _assert_small_cell_evidence_entry(result: CheckResult) -> None:
    evidence = result.details.get("evidence") or []
    entries = [e for e in evidence if e.get("indicator") == "small-cell (k<5) not checked"]
    assert len(entries) == 1
    assert entries[0]["weight"] == 0


class TestNoFabricatedSmallCell:
    """Behavioural replacement for the old source-grep (dv-5l03)."""

    def test_scored_q5_carries_not_checked_record_and_evidence(self, tmp_path: Path):
        results = _run_sensitivity(
            tmp_path,
            {
                "README.md": "# study\ninterviews with patients\nsurvey respondents\n",
                "data.csv": "email\nana@example.com\n",
            },
            {"pii_finding_count": 1},
        )
        q5 = results["sensitivity.identifier-risk"]
        assert q5.band == "likely-yes"
        small_cell = q5.details.get("small_cell") or {}
        assert small_cell.get("checked") is False
        assert "per-cell frequencies" in small_cell.get("reason", "")
        _assert_small_cell_evidence_entry(q5)
        _assert_no_fabricated_small_cell(q5)

    def test_hidden_followup_q5_carries_not_checked_record(self, tmp_path: Path):
        results = _run_sensitivity(tmp_path, {"README.md": "# clean\npublic statistics only\n"})
        q5 = results["sensitivity.identifier-risk"]
        # Hidden follow-up: not raised, but the payload is unconditional.
        assert q5.band is None
        assert q5.details.get("skipped") is True
        small_cell = q5.details.get("small_cell") or {}
        assert small_cell.get("checked") is False
        assert "per-cell frequencies" in small_cell.get("reason", "")
        _assert_small_cell_evidence_entry(q5)
        _assert_no_fabricated_small_cell(q5)
        # Q4 is not Q5: no small-cell record leaks onto other questions.
        assert "small_cell" not in results["sensitivity.consent-reb"].details

    def test_not_scanned_q5_carries_record_and_zero_weight_evidence(self, tmp_path: Path):
        results = _run_sensitivity(
            tmp_path,
            {
                "README.md": "# study\ninterviews with patients\n",
                "notes.md": "# notes\nsurvey respondents\n",
            },
        )
        q5 = results["sensitivity.identifier-risk"]
        assert q5.band == "not-scanned"
        assert q5.passed is False
        small_cell = q5.details.get("small_cell") or {}
        assert small_cell.get("checked") is False
        assert "per-cell frequencies" in small_cell.get("reason", "")
        # Fails without dv-5l03: the not-scanned branch dropped evidence.
        _assert_small_cell_evidence_entry(q5)
        _assert_no_fabricated_small_cell(q5)

    def test_not_scanned_assessment_evidence_carries_zero_weight_entry(self, tmp_path: Path):
        ds = tmp_path / "ds"
        ds.mkdir()
        readme = ds / "README.md"
        readme.write_text("# study\ninterviews with patients\n", encoding="utf-8")
        notes = ds / "notes.md"
        notes.write_text("# notes\nsurvey respondents\n", encoding="utf-8")
        out = evaluate_all(scan([readme, notes]))
        q5 = out["sensitivity.identifier-risk"]["assessment"]
        assert q5.band == "not-scanned"
        entries = [e for e in q5.evidence if e.get("indicator") == "small-cell (k<5) not checked"]
        assert len(entries) == 1
        assert entries[0]["weight"] == 0

    def test_q5_likely_no_passes_on_identifier_risk_alone(self, tmp_path: Path):
        # Accepted risk (dv-dzmf): a likely-no pass covers identifier risk
        # only; small-cell is not counted and neither passes nor fails it.
        results = _run_sensitivity(
            tmp_path,
            {
                "README.md": "# study\ninterviews with patients\n",
                "description.json": '{"d": "survey respondents"}',
                "data.csv": "a,b\n1,2\n3,4\n",
            },
        )
        q5 = results["sensitivity.identifier-risk"]
        assert q5.band == "likely-no"
        assert q5.passed is True
        assert (q5.details.get("small_cell") or {}).get("checked") is False
        _assert_small_cell_evidence_entry(q5)
        _assert_no_fabricated_small_cell(q5)

    def test_no_emission_path_claims_fabricated_small_cell(self, tmp_path: Path):
        scenarios = [
            ({"README.md": "# clean\npublic statistics only\n"}, {}),
            (
                {
                    "README.md": "# study\ninterviews with patients\n",
                    "notes.md": "# notes\nsurvey respondents\n",
                },
                {},
            ),
            (
                {
                    "README.md": "# study\ninterviews with patients\nsurvey respondents\n",
                    "data.csv": "email\nana@example.com\n",
                },
                {"pii_finding_count": 1},
            ),
            (
                {
                    "README.md": "# study\ninterviews with patients\nsurvey respondents\n",
                    "data.csv": "a,b\n1,2\n",
                },
                {},
            ),
        ]
        for index, (files, context) in enumerate(scenarios):
            sub = tmp_path / f"case{index}"
            sub.mkdir()
            results = _run_sensitivity(sub, files, context)
            for result in results.values():
                _assert_no_fabricated_small_cell(result)
            # Every Q5 path carries the same consistent record shape.
            q5 = results["sensitivity.identifier-risk"]
            assert set((q5.details.get("small_cell") or {}).keys()) == {"checked", "reason"}


def test_headless_counts_exclude_not_scanned_rows(tmp_path: Path, capsys: Any) -> None:
    """The observed inconsistency: '2 findings / Verdict ready'.

    A staged dataset whose only non-pass rows are the inventory-not-loaded
    sensitivity not-scanned rows must report 0 findings and a ready verdict
    — the reason text stays visible in the JSON report. The exit code is
    deliberately not asserted here: not-scanned rows are warning-level, so
    exit 0 predates the counting fix and does not discriminate; the stdout
    assertions below do.
    """
    from main import main

    ds = tmp_path / "dataset"
    ds.mkdir()
    (ds / "README.md").write_text(
        "# Overview\n"
        "A public-use summary file.\n\n"
        "## Files\n"
        "data.csv holds the table.\n\n"
        "## Methodology\n"
        "Aggregate counts compiled from published tables.\n\n"
        "## Missing-data codes\n"
        "Blank means not applicable.\n\n"
        "## Access\n"
        "Open licence; contact the archive.\n",
        encoding="utf-8",
    )
    (ds / "data.csv").write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
    out = tmp_path / "report.json"
    main(["--headless", str(ds), "--out", str(out)])
    captured = capsys.readouterr()
    assert "0 finding(s)" in captured.out
    assert "Verdict: ready" in captured.out

    report = json.loads(out.read_text(encoding="utf-8"))
    by_id = {c["check_id"]: c for c in report["dataset_checks"]}
    for qid in ("sensitivity.restricted-terms", "sensitivity.embargoed-files"):
        row = by_id[qid]
        assert row["band"] == "not-scanned"
        assert row["passed"] is False  # still non-passing
        assert row["details"]["skipped"] is True
        assert row["details"]["reason"] == "inventory not loaded"
