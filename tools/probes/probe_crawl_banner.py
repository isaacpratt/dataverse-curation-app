"""Probe: the crawl-failure banner sits above the queue and stays inline.

A read-only crawl failure must not open a modal and must not hide the queue:
the banner is a persistent strip between the queue header and the table, with
the reason, the last-success time and a Retry action (dv-8din).

Run: python tools/probes/probe_crawl_banner.py
"""

from __future__ import annotations

import sys

from _common import Report, boot


def main() -> int:
    app, cfg = boot()
    from ui.main_window import MainWindow

    report = Report("crawl failure banner")
    win = MainWindow(cfg)
    win.resize(1200, 800)
    win.show()
    for _ in range(10):
        app.processEvents()

    dash = win._dashboard
    dash._all_datasets = []
    dash._worker = None
    dash._last_success_at = None
    dash._on_crawl_error("connection reset by peer")
    for _ in range(6):
        app.processEvents()

    banner = dash._crawl_banner
    table = dash._table
    report.check(banner.isVisible(), "the banner is visible after a failure")
    banner_pt = banner.mapTo(dash, banner.rect().topLeft())
    table_pt = table.mapTo(dash, table.rect().topLeft())
    report.check(
        banner_pt.y() < table_pt.y(),
        "the banner sits above the queue",
        f"banner_y={banner_pt.y()} table_y={table_pt.y()}",
    )
    report.check(banner.height() > 0, "the banner has height", f"height={banner.height()}")
    report.check(
        not dash._empty_overlay.isVisible(),
        "the first-run card is not shown behind the banner",
    )

    # Success clears it and the queue returns to its normal state.
    dash._clear_crawl_banner()
    for _ in range(4):
        app.processEvents()
    report.check(not banner.isVisible(), "a successful crawl clears the banner")

    win.close()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
