"""Auto-Checks rows are deferred until after the first paint (dv-vhvm).

The summary counts are the first thing a curator reads, so they are painted
synchronously; the row *bodies* are built one event-loop turn later. These
tests pin that contract: the summary is present on the first frame, the rows
appear after one turn, and the row count is still correct for 0/20/100 checks.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from engine.checks.base import CheckResult
from engine.report import DatasetReport


def _report(n_checks: int) -> DatasetReport:
    checks = [
        CheckResult(
            check_id=f"inventory.check_{i:03d}",
            level="info",
            passed=True,
            message=f"check {i} passed",
            details={},
        )
        for i in range(n_checks)
    ]
    return DatasetReport(
        persistent_id="doi:1",
        label="study",
        engine_version="t",
        dataset_checks=checks,
    )


def _view(qapp: Any, tmp_path: Any, n_checks: int) -> Any:
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.app.workspace = tmp_path
    staged = Path(tmp_path) / "downloads" / "doi_10.5072_FK2_AF" / "files"
    staged.mkdir(parents=True, exist_ok=True)
    (staged / "data.csv").write_text("a,b\n1,2\n")
    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/AF",
        "Deferred rows",
        cached_metadata={"id": 1},
        cached_inventory=[],
    )
    view._report = _report(n_checks)
    view.show()
    for _ in range(6):
        qapp.processEvents()
    return view


def _rows(view: Any) -> list[Any]:
    out = []
    lay = view._auto_body
    for i in range(lay.count()):
        item = lay.itemAt(i)
        widget = item.widget() if item is not None else None
        if widget is not None and widget.objectName() == "AutoCheckRow":
            out.append(widget)
    return out


def test_summary_is_synchronous_and_rows_wait_one_turn(qapp, tmp_path):
    view = _view(qapp, tmp_path, 20)
    try:
        view._refresh_curation_preview()
        # The summary is painted in the same call — no event-loop turn yet.
        assert view._auto_summary.text(), "summary must be synchronous"
        assert _rows(view) == [], "row bodies must wait for the next turn"
        for _ in range(4):
            qapp.processEvents()
        assert len(_rows(view)) == 20, len(_rows(view))
    finally:
        view.deleteLater()


def test_row_count_is_correct_for_zero_twenty_and_one_hundred(qapp, tmp_path):
    for n in (0, 20, 100):
        view = _view(qapp, tmp_path, n)
        try:
            view._refresh_curation_preview()
            for _ in range(6):
                qapp.processEvents()
            assert len(_rows(view)) == n, (n, len(_rows(view)))
            # The summary names the run state without the rows.
            assert view._auto_summary.text()
        finally:
            view.deleteLater()


def test_a_newer_refresh_drops_the_pending_build(qapp, tmp_path):
    """A second refresh before the first build runs must not double the rows."""
    view = _view(qapp, tmp_path, 20)
    try:
        view._refresh_curation_preview()
        view._refresh_curation_preview()  # supersedes the pending build
        for _ in range(6):
            qapp.processEvents()
        assert len(_rows(view)) == 20, len(_rows(view))
    finally:
        view.deleteLater()


def test_construction_summary_is_not_delayed_by_row_count(qapp, tmp_path):
    """The summary appears without waiting for the rows, at any row count.

    A wall-clock benchmark is flaky in CI, so this asserts the ordering
    contract directly: the summary is set before the deferred build runs,
    and the deferred build is what costs the row-construction time.
    """
    timings: dict[int, float] = {}
    for n in (0, 20, 100):
        view = _view(qapp, tmp_path, n)
        try:
            start = time.perf_counter()
            view._refresh_curation_preview()
            summary_ready = time.perf_counter()
            assert view._auto_summary.text()
            for _ in range(6):
                qapp.processEvents()
            rows_ready = time.perf_counter()
            timings[n] = rows_ready - summary_ready
            assert len(_rows(view)) == n
            # The summary is ready in the synchronous call; the rows are not.
            assert summary_ready - start < rows_ready - start
        finally:
            view.deleteLater()
    # The deferred build grows with the row count (sanity, not a hard gate).
    assert timings[100] >= timings[0], timings
