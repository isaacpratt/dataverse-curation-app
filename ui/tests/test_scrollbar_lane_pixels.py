"""Rendered-pixel regression for the dataset scrollbar lane (dv-f5yx).

Root cause (proven by trace): under the Windows platform style
(``windows11``/``windowsvista``, the real app's style), the vertical
groove of a ``QScrollArea`` is painted as a per-pixel checkerboard of
the QSS lane colour and palette ``Light`` (= ``SURFACE_RAISED``), no
matter what the QSS groove/background says. Every prior lane check ran
offscreen under the default Fusion style — where the lane is uniform —
or asserted stylesheet strings, so they passed while the real window
showed a raised-coloured strip beside the content. Fix: ``apply_theme``
forces Fusion once at startup, so the QSS lane colour (``SURFACE_PAGE``
for the dataset/response scroll areas) is what actually renders.

These tests set the windows11 style *before* the production theme path
(``apply_theme``) — simulating a fresh Windows startup — then build the
real ``DatasetDetailView`` at 1440x900 with the main bar naturally
visible and count the rendered pixels in the bar rect. They fail on
the pre-fix code (raised colour = ~27% of bar pixels) and pass after.
"""

from collections import Counter
from typing import Any

import pytest

PID = "doi:10.5072/FK2/LANEPIXELS"


def _pump(app: Any, rounds: int = 12) -> None:
    for _ in range(rounds):
        app.processEvents()


def _lane_colours(view: Any, bar: Any) -> Counter[str]:
    from PySide6.QtCore import QPoint

    top_left = bar.mapTo(view, QPoint(0, 0))
    x0, y0, w, h = top_left.x(), top_left.y(), bar.width(), bar.height()
    img = view.grab().toImage()
    counts: Counter[str] = Counter()
    for yy in range(y0, y0 + h):
        for xx in range(x0, x0 + w):
            counts[img.pixelColor(xx, yy).name().lower()] += 1
    return counts


def _assert_lane_is_page(view: Any, bar: Any, theme_name: str, label: str) -> None:
    from ui.theme import role

    assert bar.isVisible(), f"{label} bar is not naturally visible"
    assert bar.maximum() > 0, f"{label} bar maximum is 0 (nothing to scroll)"
    page = role("SURFACE_PAGE", theme_name).lower()
    raised = role("SURFACE_RAISED", theme_name).lower()
    handle = role("BORDER_SUBTLE", theme_name).lower()
    counts = _lane_colours(view, bar)
    total = sum(counts.values())
    raised_share = counts.get(raised, 0) / total if total else 0.0
    assert raised_share <= 0.005, (
        f"{label} lane ({theme_name}) is checkerboarded with the raised "
        f"colour: raised={counts.get(raised, 0)}/{total} ({raised_share:.1%}), "
        f"colours={counts.most_common(4)}"
    )
    non_handle = {c: n for c, n in counts.items() if c != handle}
    dominant = max(non_handle.items(), key=lambda kv: kv[1])[0]
    assert dominant == page, (
        f"{label} lane dominant non-handle colour is {dominant}, expected "
        f"page colour {page}; colours={counts.most_common(4)}"
    )


def _view_with_tall_report(qapp: Any, tmp_path: Any) -> Any:
    """Real detail view whose main column overflows at 1440x900 (dv-f5yx trace recipe)."""
    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(
        cfg, PID, "Lane pixels", cached_metadata={"id": 1}, cached_inventory=[]
    )
    try:
        view._auto_load_timer.stop()
    except Exception:
        pass
    view.resize(1440, 900)
    view.show()
    _pump(qapp)
    from engine.checks.base import CheckResult
    from engine.report import DatasetReport, FileEntry

    files = [
        FileEntry(
            path=f"data/f{i:02d}.csv",
            size_bytes=10,
            mime_type="text/csv",
            checks=[
                CheckResult(
                    check_id="format.csv.openable",
                    level="error",
                    passed=False,
                    message="ragged rows",
                    details={"path": f"data/f{i:02d}.csv"},
                )
            ],
        )
        for i in range(40)
    ]
    view._report = DatasetReport(
        persistent_id=PID,
        label="probe",
        engine_version="t",
        dataset_checks=[
            CheckResult(
                check_id="metadata.license",
                level="warning",
                passed=True,
                message="license present",
                details={},
            )
        ],
        files=files,
    )
    view._refresh_curation_preview()
    view._refresh_files_placeholder()
    _pump(qapp)
    return view


@pytest.mark.parametrize("theme_name", ["light", "dark"])
def test_dataset_and_response_lanes_match_page_pixels(
    qapp: Any, tmp_path: Any, monkeypatch: Any, theme_name: str
) -> None:
    """Main + Response lanes render as SURFACE_PAGE under the Windows style path."""
    from PySide6.QtWidgets import QScrollArea, QStyleFactory

    win_style = QStyleFactory.create("windows11")
    if win_style is None:
        pytest.skip("windows11 style unavailable in this Qt build")

    from ui import theme

    view = None
    try:
        # Fresh-startup simulation: the session qapp already ran the
        # install-once block, so re-arm it, then put the platform style
        # in place *before* the production theme path runs.
        monkeypatch.setattr(theme, "_APP_QSS_INSTALLED", False)
        qapp.setStyle(win_style)
        theme.set_active_theme(theme_name)
        theme.apply_theme(qapp, theme_name, retheme=True)
        _pump(qapp)

        view = _view_with_tall_report(qapp, tmp_path)
        _assert_lane_is_page(view, view._scroll.verticalScrollBar(), theme_name, "main")

        view._show_response_page()
        _pump(qapp)
        response_scroll = view.findChild(QScrollArea, "DetailResponseScroll")
        assert response_scroll is not None
        _assert_lane_is_page(view, response_scroll.verticalScrollBar(), theme_name, "response")
    finally:
        if view is not None:
            view.close()
            view.deleteLater()
        fusion = QStyleFactory.create("fusion")
        if fusion is not None:
            qapp.setStyle(fusion)
        theme.set_active_theme("light")
        theme.apply_theme(qapp, "light", retheme=True)
        _pump(qapp, 6)
