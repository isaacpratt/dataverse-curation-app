"""Probe: a 200-file manifest keeps its geometry (dv-como).

A long manifest is the case where the content-fit contract is easiest to
break: the tree must grow to every visible row so the page scrolls (never an
inner manifest scrollbar), the columns must still fit the viewport without
clipping, and a filter must shrink both the rows and the tree height.

Run: python tools/probes/probe_manifest_200_files.py
"""

from __future__ import annotations

import sys

from _common import Report, boot

FILES = 200
ROW_HEIGHT = 30


def _visible_rows(tree) -> int:
    """Rows the tree currently paints, expanded children included."""
    model = tree.model()
    if model is None:
        return 0
    count = 0
    stack = [tree.rootIndex()]
    while stack:
        parent = stack.pop()
        rows = model.rowCount(parent)
        count += rows
        for row in range(rows):
            index = model.index(row, 0, parent)
            if model.hasChildren(index) and tree.isExpanded(index):
                stack.append(index)
    return count


def _row_names(tree) -> list[str]:
    model = tree.model()
    if model is None:
        return []
    names = []
    for row in range(model.rowCount()):
        item = model.item(row, 0)
        names.append(item.text() if item is not None else "")
    return names


def _rows_in_viewport(tree) -> int:
    """Count model rows whose visual rect intersects the tree viewport.

    This is the real "laid out" check: a row hidden by a fixed window
    (clipped outside the viewport) is not the same as a row missing
    from the model.
    """
    model = tree.model()
    if model is None:
        return 0
    viewport = tree.viewport()
    count = 0
    for row in range(model.rowCount()):
        rect = tree.visualRect(model.index(row, 0))
        if rect.top() < viewport.height() and rect.bottom() > 0:
            count += 1
    return count


def main() -> int:
    app, cfg = boot()
    from ui import dataset as dd

    # The view fetches metadata on a timer; this probe measures the manifest
    # only, so the fetch is stubbed out (no network).
    dd.DatasetDetailView._on_load_metadata = lambda self: None

    report = Report("200-file manifest")
    view = dd.DatasetDetailView(cfg, "doi:10.5072/FK2/MANIFEST200", "Manifest 200")
    view.resize(1200, 900)
    view.show()
    for _ in range(10):
        app.processEvents()

    # Flat names keep this a manifest test, not a folder-grouping test: every
    # row is visible at once.
    rows = [
        (f"file_{i:03d}.csv", 1024 + i, "text/csv", f"file_{i:03d}.csv") for i in range(FILES - 2)
    ]
    rows.extend(
        [
            ("needle_a.csv", 2048, "text/csv", "needle_a.csv"),
            ("needle_b.csv", 4096, "text/csv", "needle_b.csv"),
        ]
    )
    view._all_file_rows = rows
    # The empty-state swap happened before these rows existed.
    view._show_file_empty(False)
    view._apply_file_filter_internal()
    for _ in range(10):
        app.processEvents()

    tree = view._file_tree
    hdr = tree.header()
    model = tree.model()
    header_height = hdr.height() if hdr is not None else 30

    report.check(
        model is not None and model.rowCount() == FILES,
        "the model carries every one of the 200 files",
        f"rows={0 if model is None else model.rowCount()}",
    )
    visible = _visible_rows(tree)
    report.check(
        visible == FILES,
        "all 200 rows are in the model (none dropped from the tree)",
        f"visible={visible}",
    )
    shown = _rows_in_viewport(tree)
    report.check(
        shown == FILES,
        "all 200 rows intersect the tree viewport (none clipped by a fixed window)",
        f"shown={shown}",
    )
    report.check(
        tree.height() >= header_height + FILES * ROW_HEIGHT,
        "the tree grew to every visible row",
        f"height={tree.height()} needed={header_height + FILES * ROW_HEIGHT}",
    )
    report.check(
        tree.verticalScrollBar().maximum() == 0,
        "the manifest has no inner vertical scrollbar",
        f"maximum={tree.verticalScrollBar().maximum()}",
    )
    report.check(
        view._scroll.verticalScrollBar().maximum() > 0,
        "the page scrolls instead of trapping the 200 rows in the manifest",
        f"page_max={view._scroll.verticalScrollBar().maximum()}",
    )

    widths = [hdr.sectionSize(i) for i in range(hdr.count())]
    viewport = tree.viewport().width()
    print(f"  [note] widths={widths} viewport={viewport} height={tree.height()}")
    report.check(
        all(width > 0 for width in widths),
        "every column has a width",
        f"widths={widths}",
    )
    report.check(
        widths[0] >= 260,
        "the Name column keeps its 260px floor",
        f"width={widths[0]}",
    )
    report.check(
        sum(widths) <= viewport,
        "the columns fit the viewport (no horizontal clipping)",
        f"total={sum(widths)} viewport={viewport}",
    )

    # The search must rebuild the tree, not leave 200 rows under a 2-row count.
    view._file_filter.setText("needle")
    view._apply_file_filter_internal()
    for _ in range(8):
        app.processEvents()
    names = _row_names(tree)
    report.check(
        len(view._file_tree_rows) == 2,
        "the filter keeps only the matching rows",
        f"rows={len(view._file_tree_rows)}",
    )
    report.check(
        names == ["needle_a.csv", "needle_b.csv"],
        "the filtered tree shows the matching files",
        f"names={names}",
    )
    report.check(
        tree.height() < header_height + FILES * ROW_HEIGHT,
        "the tree shrinks to the filtered row count",
        f"height={tree.height()}",
    )
    report.check(
        tree.verticalScrollBar().maximum() == 0,
        "the filtered tree still has no inner scrollbar",
        f"maximum={tree.verticalScrollBar().maximum()}",
    )

    # Two rows fit only if the filter results were named for the search.
    view.close()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
