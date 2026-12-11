"""Sensitivity counting consistency (dv-vg2f).

Not-scanned sensitivity rows are warning + passed=False + details.skipped.
``engine.status.classify`` (details.skipped first) is the single source of
truth: they classify Skipped, never count as findings on any surface, and
stay non-passing. Q5 small-cell counting is deprecated — the runner must
not fabricate a boolean for it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from engine.checks._util import missing_library
from engine.checks.base import CheckResult
from engine.status import classify, finding_counts, summarize

REPO_ROOT = Path(__file__).resolve().parents[2]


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


class TestNoFabricatedSmallCell:
    def test_runner_has_no_hard_coded_small_cell(self):
        source = (REPO_ROOT / "engine" / "runner.py").read_text(encoding="utf-8")
        assert '"small_cell": False' not in source
        assert "small_cell" not in source

    def test_scoring_has_no_small_cell_signal(self):
        source = (REPO_ROOT / "engine" / "assessment" / "scoring.py").read_text(encoding="utf-8")
        assert "Q5_SMALL_CELL" not in source
        assert '"small cell (k<5)"' not in source


def test_headless_counts_exclude_not_scanned_rows(tmp_path: Path, capsys: Any) -> None:
    """The observed inconsistency: '2 findings / Verdict ready / exit 0'.

    A staged dataset whose only non-pass rows are the inventory-not-loaded
    sensitivity not-scanned rows must report 0 findings, a ready verdict,
    and exit 0 — the reason text stays visible in the JSON report.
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
    code = main(["--headless", str(ds), "--out", str(out)])
    captured = capsys.readouterr()
    assert code == 0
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
