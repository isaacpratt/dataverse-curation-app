"""Probe: collapsing the Response sidebar keeps the top content put (dv-a2os).

Builds the real detail page offscreen with a long multi-line header and
sixteen sections, then at 1440x900 and 1280x800 clicks the real
collapse/expand toggles from the positions the old lead-line anchor
missed — inside the header, in the margin gap above a section lead,
deep in a paragraph, in the footer, and pinned at the bottom — and
checks the character at the viewport top keeps its screen y after the
settle loop has fully disarmed (plus a grace period, so a late rewrap
frame cannot sneak past the check).

On the pre-fix code the header and gap cases drifted by the rewrap
above the top (measured −32 px and −128 px at 1440x900) because no
anchor was taken at all.

    python tools/probes/probe_response_anchor.py
"""

from __future__ import annotations

import sys
from typing import Any

import _common
from PySide6.QtCore import QPoint
from PySide6.QtGui import QTextCursor

HEADER = (
    "Dear depositor,\n\n"
    "Thank you for submitting this dataset for review. We have checked the "
    "record against the repository guidelines and found a number of items "
    "that need attention before the dataset can be published. The following "
    "list describes each issue in turn, with a short explanation of what "
    "we are asking you to change and why it matters for reuse.\n\n"
    "Please work through the items below, revise the metadata and files "
    "where requested, and then let us know once the changes are complete. "
    "If anything is unclear, reply to this message and we will discuss it.\n\n"
    "Items to address:"
)
FOOTER = (
    "Thank you for your work on this record. Please resubmit once the "
    "items above are addressed.\nWith regards,\nThe curation team."
)


def _section(sid: str, index: int) -> dict[str, Any]:
    para = (
        f"Section {index} addresses finding number {index} in some detail. "
        "Please revise the metadata so that the record is complete, accurate, "
        "and clear for reusers who arrive later from the catalogue. "
        "Additional context about provenance, methods, and coverage helps. "
    ) * 3
    return {
        "id": sid,
        "kind": "metadata",
        "label": f"Field {index}",
        "field": f"Field {index}",
        "level": "required",
        "requirement": f"Field {index} is required",
        "message": para,
        "template": para,
        "default_message": para,
        "finding_key": sid,
        "disposition": "",
        "included": True,
    }


def _pump(app: Any, rounds: int = 6) -> None:
    for _ in range(rounds):
        app.processEvents()


def _char_y(composer: Any, position: int, viewport: Any) -> int:
    editor = composer._letter_edit
    cursor = QTextCursor(editor.document())
    cursor.setPosition(position)
    rect = editor.cursorRect(cursor)
    return int(editor.viewport().mapTo(viewport, QPoint(0, rect.y())).y())


def _wait_settle_done(app: Any, composer: Any) -> None:
    from PySide6.QtTest import QTest

    for _ in range(600):
        if composer._anchor_bar is None:
            break
        QTest.qWait(10)
        app.processEvents()
    QTest.qWait(400)
    app.processEvents()


def _toggle_case(
    app: Any,
    report: Any,
    composer: Any,
    bar: Any,
    viewport: Any,
    label: str,
    setup: Any,
) -> None:
    """Position (expanded), then collapse and expand, checking the top char."""
    if composer.is_collapsed():
        composer.set_collapsed(False)
        _wait_settle_done(app, composer)
    setup()
    anchor = composer._scroll_anchor()
    if anchor is None or not isinstance(anchor[1], int):
        report.check(False, f"{label}: document anchor captured", f"anchor={anchor!r}")
        return
    pos, y = int(anchor[1]), int(anchor[2])
    before_bar = bar.value()
    composer._recommendations_collapse_btn.click()
    _wait_settle_done(app, composer)
    after = _char_y(composer, pos, viewport)
    report.check(
        abs(after - y) <= 3,
        f"{label}: collapse keeps the top char",
        f"char@{pos} y {y}->{after} bar {before_bar}->{bar.value()}/{bar.maximum()}",
    )
    anchor2 = composer._scroll_anchor()
    if anchor2 is None or not isinstance(anchor2[1], int):
        report.check(False, f"{label}: expand anchor captured", f"anchor={anchor2!r}")
        return
    pos2, y2 = int(anchor2[1]), int(anchor2[2])
    collapsed_bar = bar.value()
    composer._collapse_show.click()
    _wait_settle_done(app, composer)
    after2 = _char_y(composer, pos2, viewport)
    report.check(
        abs(after2 - y2) <= 3,
        f"{label}: expand keeps the top char",
        f"char@{pos2} y {y2}->{after2} bar {collapsed_bar}->{bar.value()}/{bar.maximum()}",
    )


def _run_size(app: Any, cfg: Any, report: Any, width: int, height: int) -> None:
    from PySide6.QtTest import QTest

    from ui.dataset import DatasetDetailView
    from ui.dataset.response_letter import FOOTER_KEY

    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/ANCHORPROBE",
        "A dataset",
        cached_metadata={"id": 1},
        cached_inventory=[],
    )
    view.resize(width, height)
    view.show()
    _pump(app, 10)
    view._show_response_page()
    _pump(app, 10)
    composer = view._response_composer
    composer.set_data(
        [_section(f"s{i}", i) for i in range(16)],
        ruleset={"response_header": HEADER, "response_footer": FOOTER},
        title="A dataset",
        persistent_id="doi:10.5072/FK2/ANCHORPROBE",
    )
    _pump(app, 10)
    QTest.qWait(250)
    scroll = composer._scroll_area()
    assert scroll is not None
    bar = scroll.verticalScrollBar()
    viewport = scroll.viewport()
    tag = f"{width}x{height}"

    def place_char(pos: int, y: int) -> None:
        bar.setValue(bar.value() + _char_y(composer, pos, viewport) - y)
        QTest.qWait(100)
        app.processEvents()

    def place_lead_y(sid: str, y: int) -> None:
        lead = composer._section_top_in_viewport(sid, viewport)
        assert lead is not None
        bar.setValue(bar.value() + int(lead) - y)
        QTest.qWait(100)
        app.processEvents()

    _toggle_case(
        app,
        report,
        composer,
        bar,
        viewport,
        f"{tag} header zone",
        lambda: place_lead_y("s0", 120),
    )
    start5 = composer._letter_edit.section_start("s5")
    assert start5 is not None
    _toggle_case(
        app,
        report,
        composer,
        bar,
        viewport,
        f"{tag} boundary gap",
        lambda: place_char(int(start5), 2),
    )
    end7 = composer._letter_edit.section_end("s7")
    assert end7 is not None
    _toggle_case(
        app,
        report,
        composer,
        bar,
        viewport,
        f"{tag} deep paragraph",
        lambda: place_char(int(end7) - 12, -37),
    )
    footer_start = composer._letter_edit.range_for(FOOTER_KEY)
    assert footer_start is not None
    # Shorten the window so the footer's first line can reach the top
    # (at full height it sits too close to the end and clamps to the
    # bottom pin instead).
    view.resize(width, height - 500)
    _pump(app, 6)
    try:
        _toggle_case(
            app,
            report,
            composer,
            bar,
            viewport,
            f"{tag} footer zone",
            lambda: place_char(int(footer_start[0]), -20),
        )
    finally:
        view.resize(width, height)
        _pump(app, 6)

    # Pinned to the bottom: both toggles keep the new maximum.
    if composer.is_collapsed():
        composer.set_collapsed(False)
        _wait_settle_done(app, composer)
    bar.setValue(bar.maximum())
    QTest.qWait(100)
    app.processEvents()
    composer._recommendations_collapse_btn.click()
    _wait_settle_done(app, composer)
    report.check(
        bar.value() == bar.maximum(),
        f"{tag} bottom pinned on collapse",
        f"bar={bar.value()}/{bar.maximum()}",
    )
    composer._collapse_show.click()
    _wait_settle_done(app, composer)
    report.check(
        bar.value() == bar.maximum(),
        f"{tag} bottom pinned on expand",
        f"bar={bar.value()}/{bar.maximum()}",
    )
    view.close()
    view.deleteLater()
    _pump(app)


def main() -> int:
    app, cfg = _common.boot()
    report = _common.Report("Response sidebar anchor")
    _run_size(app, cfg, report, 1440, 900)
    _run_size(app, cfg, report, 1280, 800)
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
