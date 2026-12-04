"""Variable-dictionary coverage + manifest coverage suffix (dv-tfy)."""

from typing import Any


def _coverage_report() -> Any:
    from engine.checks.base import CheckResult
    from engine.report import DatasetReport

    result = CheckResult(
        check_id="metadata.var_coverage",
        level="warning",
        passed=False,
        message="1 tabular file(s) without variable documentation: data/x.tab",
        details={
            "coverage": {"data/survey.tab": {"labeled": 2, "total": 3}},
            "variables": {
                "data/survey.tab": {
                    "age": {"label": "Age in years", "type": "numeric"},
                    "sex": {"label": "Sex", "type": "categorical"},
                }
            },
        },
    )
    return DatasetReport(
        persistent_id="doi:1",
        label="x",
        engine_version="t",
        dataset_checks=[result],
    )


def test_variable_coverage_reads_report_details(qapp):
    from ui.checks_tree import variable_coverage

    coverage = variable_coverage(_coverage_report())
    assert coverage["data/survey.tab"] == {"labeled": 2, "total": 3}
    assert variable_coverage(None) == {}


def test_manifest_scan_column_shows_coverage(qapp):
    from ui.checks_tree import build_tree_model

    report = _coverage_report()
    model = build_tree_model([("data/survey.tab", 12, "TAB", "")], report, lambda _p: True)
    # "data/survey.tab" gets a folder node; the file row is its child.
    folder = model.item(0, 0)
    scan = folder.child(0, 3).text()
    assert "2/3 variables documented" in scan
    assert "2 of 3 variables have labels" in folder.child(0, 0).toolTip()
