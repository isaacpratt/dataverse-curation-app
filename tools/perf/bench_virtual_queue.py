"""Benchmark: virtual queue table vs the 2,000-row paint cap (dv-udoj).

The queue caps painting at 2,000 rows because a ``QTableWidget`` allocates one
heap item per cell. This harness builds the same 25k synthetic rows and times
the three operations a curator feels — the filter + repaint, a keystroke that
narrows the set, and a sort — for:

* the current capped ``QTableWidget`` (2,000 painted rows);
* an uncapped ``QTableWidget`` (25,000 painted rows), the problem case;
* the ``QAbstractTableModel`` + ``QTableView`` prototype (visible rows only).

Run::

    uv run python tools/perf/bench_virtual_queue.py
    uv run python tools/perf/bench_virtual_queue.py --rows 25000 --markdown

Nothing here touches the network or the user's workspace.
"""

from __future__ import annotations

import argparse
import os
import pathlib
import statistics
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.perf.bench_paint_window import _synthetic_rows  # noqa: E402

DEFAULT_ROWS = 25_000
REPEATS = 5


def _boot():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from curation.config import Config
    from ui.dashboard import DashboardView
    from ui.theme import apply_theme

    apply_theme(app)
    cfg = Config()
    cfg.dataverse.api_token = ""
    cfg.app.workspace = pathlib.Path(tempfile.mkdtemp(prefix="bench_ws_"))
    dash = DashboardView(cfg)
    dash.resize(1280, 800)
    dash.show()
    app.processEvents()
    return app, dash


def _time(callable_, repeats: int = REPEATS) -> float:
    samples = []
    for index in range(repeats + 1):
        start = time.perf_counter()
        callable_()
        elapsed = time.perf_counter() - start
        if index:
            samples.append(elapsed)
    return statistics.median(samples)


def _measure_capped(app, dash, rows: list[dict], cap: int) -> dict[str, float]:
    from ui.dashboard import DashboardView

    DashboardView._MAX_PAINTED_ROWS = cap
    dash._all_datasets = rows
    dash._filter_edit.setText("")
    dash._apply_filter()
    app.processEvents()

    filter_seconds = _time(lambda: (dash._apply_filter(), app.processEvents()))

    def keystroke(term: str) -> None:
        dash._filter_edit.setText(term)
        dash._apply_filter()
        app.processEvents()

    wide = _time(lambda: keystroke("Dataset"))
    narrow = _time(lambda: keystroke("Dataset 012"))
    dash._filter_edit.setText("")
    dash._apply_filter()
    app.processEvents()

    def sort() -> None:
        from PySide6.QtCore import Qt

        dash._table.sortItems(0, Qt.SortOrder.AscendingOrder)
        app.processEvents()

    sort_seconds = _time(sort)
    return {
        "filter": filter_seconds,
        "keystroke": wide,
        "keystroke_narrow": narrow,
        "sort": sort_seconds,
        "painted": float(min(cap, len(rows))),
    }


def _measure_virtual(app, dash, rows: list[dict]) -> dict[str, float]:
    from PySide6.QtCore import Qt

    from ui.dashboard import COLUMNS
    from ui.queue_table import VirtualQueueTable

    columns = [(key, header, visible) for key, header, visible in COLUMNS]
    view = VirtualQueueTable(
        columns,
        widths=dict.fromkeys(range(len(columns)), 120),
        text_fn=lambda ds, key: dash._cell_text(ds, key),
        sort_fn=lambda ds, key: dash._cell_sort_key(ds, key),
        tip_fn=lambda ds, key: dash._cell_text(ds, key),
    )
    view.resize(1280, 400)
    view.show()
    app.processEvents()

    def paint() -> None:
        view.set_rows(rows)
        app.processEvents()

    filter_seconds = _time(lambda: (paint(),))

    def keystroke(term: str) -> None:
        view.set_rows([ds for ds in rows if term.lower() in str(ds.get("title", "")).lower()])
        app.processEvents()

    wide = _time(lambda: keystroke("Dataset"))
    narrow = _time(lambda: keystroke("Dataset 012"))
    view.set_rows(rows)
    app.processEvents()

    sort_seconds = _time(
        lambda: (view.sortItems(0, Qt.SortOrder.AscendingOrder), app.processEvents())
    )
    view.close()
    return {
        "filter": filter_seconds,
        "keystroke": wide,
        "keystroke_narrow": narrow,
        "sort": sort_seconds,
        "painted": 0.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=DEFAULT_ROWS)
    parser.add_argument("--markdown", action="store_true", help="print a markdown table")
    args = parser.parse_args(argv)

    app, dash = _boot()
    rows = _synthetic_rows(args.rows)
    results: list[tuple[str, dict[str, float]]] = []
    results.append(("capped QTableWidget (2,000)", _measure_capped(app, dash, rows, 2_000)))
    results.append(("uncapped QTableWidget (25,000)", _measure_capped(app, dash, rows, args.rows)))
    results.append(("virtual QTableView (visible only)", _measure_virtual(app, dash, rows)))

    if args.markdown:
        print("| queue | filter + paint | keystroke (all) | keystroke (few) | sort |")
        print("| --- | --- | --- | --- | --- |")
        for label, r in results:
            print(
                f"| {label} | {r['filter']:.3f} s | {r['keystroke']:.3f} s | "
                f"{r['keystroke_narrow']:.3f} s | {r['sort']:.3f} s |"
            )
    else:
        for label, r in results:
            print(
                f"{label:38} filter {r['filter']:.3f}s  keystroke {r['keystroke']:.3f}s  "
                f"narrow {r['keystroke_narrow']:.3f}s  sort {r['sort']:.3f}s"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
