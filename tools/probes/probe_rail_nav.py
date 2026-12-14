"""Probe: one navigation map (dv-6wb).

The rail is the single navigation home and stays visible at every
window width and in both sidebar fold states. The sidebar Sections
card and the top-bar Sections button are gone; the sidebar toggle
(in the sidebar header while open, in the Dataset checks header
while closed) folds and restores the sidebar.

Run: python tools/probes/probe_rail_nav.py
"""

from __future__ import annotations

import sys

from _common import Report, boot


def main() -> int:
    app, cfg = boot()
    from ui import dataset as dd

    # The view fetches the dataset's metadata on a timer; the probe only
    # exercises navigation chrome, so the fetch is stubbed out (no network).
    dd.DatasetDetailView._on_load_metadata = lambda self: None

    report = Report("one navigation map")
    view = dd.DatasetDetailView(cfg, "doi:10.5072/FK2/RAILNAV", "Rail nav probe")
    # A wide window, so the sidebar starts unfolded and the toggle is what
    # folds it. At 960px the width rule has already folded it
    # (``_SIDEBAR_COLLAPSE_BELOW`` is 1100), which the pytest suite
    # ``ui/tests/test_responsive_960.py`` covers; this probe is about the
    # toggle, so it starts from the state the toggle acts on.
    view.resize(1400, 800)
    view.show()
    for _ in range(12):
        app.processEvents()

    # The rail is present, un-hideable and has both lenses addressable.
    report.check(hasattr(view, "_rail"), "the workflow rail exists")
    report.check(not view._rail.isHidden(), "the rail is visible")

    # The sidebar Sections card and top-bar Sections button are gone.
    for attr in ("_nav_card", "_sections_btn", "_sections_menu", "_sidebar_collapse_btn"):
        report.check(not hasattr(view, attr), f"{attr} is gone")
    # The rail-pinned toggle host (dv-j4z1 supersedes dv-2kty) is gone.
    report.check(not hasattr(view, "_rail_toggle_host"), "_rail_toggle_host is gone")

    # The toggle is the one sidebar control and starts visible.
    toggle = getattr(view, "_sidebar_toggle_btn", None)
    report.check(toggle is not None, "the header sidebar toggle exists")
    if toggle is None:
        view.close()
        return report.finish()
    report.check(not toggle.isHidden(), "the sidebar toggle is visible")
    report.check(
        not toggle.text() and bool(toggle.toolTip()) and bool(toggle.accessibleName()),
        "the sidebar toggle is icon-only with a tooltip and accessible name",
    )

    # Fold the sidebar: the log stays in the sidebar (hidden with it);
    # the rail stays.
    report.check(not view._side_scroll.isHidden(), "the sidebar starts unfolded")
    view._toggle_sidebar()
    for _ in range(8):
        app.processEvents()
    report.check(view._side_scroll.isHidden(), "the sidebar folds via the toggle")
    report.check(not view._rail.isHidden(), "the rail is visible while folded")
    from PySide6.QtWidgets import QFrame as _QFrame

    meta_top = view._meta_card.findChild(_QFrame, "CardTopBar")
    report.check(
        meta_top is not None and toggle.parentWidget() is meta_top and toggle.isVisible(),
        "the folded toggle sits in the Dataset checks header (not the rail)",
        f"parent={toggle.parentWidget().objectName() if toggle.parentWidget() else None}",
    )
    log_card = getattr(view, "_dataset_log_card", None)
    if log_card is not None:
        found_in_main = any(
            view._main_wrap.itemAt(i).widget() is log_card for i in range(view._main_wrap.count())
        )
        found_in_side = view._side_stack.indexOf(log_card) >= 0
        report.check(
            not found_in_main and found_in_side,
            "the dataset log stays a sidebar tab when folded (hidden with it)",
        )

    # Unfold: the sidebar returns; the rail stays. The toggle rides back
    # in the sidebar header band beside the tab buttons (dv-j4z1).
    view._toggle_sidebar()
    for _ in range(8):
        app.processEvents()
    report.check(not view._side_scroll.isHidden(), "the sidebar unfolds via the toggle")
    report.check(not view._rail.isHidden(), "the rail is visible while unfolded")
    report.check(
        toggle.parentWidget() is view._sidebar_header_band
        and view._sidebar_header_band.isAncestorOf(view._side_tab_bar),
        "the unfolded toggle sits in the sidebar header band beside the tabs",
    )
    report.check(
        (toggle.width(), toggle.height()) == (36, 36) and toggle.isVisible(),
        "the toggle is a fixed standard-height (36px) visible button",
        f"size={toggle.width()}x{toggle.height()} visible={toggle.isVisible()}",
    )

    view.close()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
