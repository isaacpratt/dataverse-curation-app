"""Probe: the crawl-failure banner sits above the queue and stays inline.

A read-only crawl failure must not open a modal and must not hide the queue:
the banner is a persistent strip between the queue header and the table, with
the reason, the last-success time and a Retry action (dv-8din).

The dv-oq4q token gate is the deliberate exception (dv-dash): a refusal
before discovery raises no banner and no new element — the same assembled
line goes in the status pill's existing message label under the queue.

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

    # dv-dash: a token refusal takes the status-pill placement instead.
    from datetime import UTC, datetime

    dash._last_success_at = datetime(2026, 12, 15, 19, 55, tzinfo=UTC)
    dash._on_crawl_error(
        "Dataverse rejected the configured API token (HTTP 401). "
        "Replace the token in Settings, then refresh.\n\nTraceback (most recent call last):\n  fake"
    )
    for _ in range(4):
        app.processEvents()
    report.check(not banner.isVisible(), "a token refusal does not raise the crawl banner")
    pill_text = dash._progress.fullText()
    report.check(
        "The refresh failed: Dataverse rejected the request" in pill_text,
        "the refusal headline is in the status pill message label",
        pill_text,
    )
    report.check(
        "Showing the last successful results from 2026-12-15 19:55." in pill_text,
        "the last-success stamp rides along in the pill",
        pill_text,
    )
    report.check(
        "datasets shown" in dash._status_lbl.text(),
        "the scope line keeps the normal status text beside the refusal",
        dash._status_lbl.text(),
    )
    report.check(
        not dash._empty_overlay.isVisible(),
        "the first-run card stays hidden while the refusal stands",
    )

    win.close()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
