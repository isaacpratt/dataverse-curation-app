"""Probe: the Response composer (letter + recommendations, arrows, copy).

Builds the real detail page offscreen, seeds a ruleset-shaped completeness
list, and drives the composer the way a curator does: switch a finding off,
reorder one, filter, collapse the sidebar, reset a paragraph. The checks are
the ones pytest cannot see: the two columns' geometry, the connector
overlay's visibility, and that the working copy round-trips through the page.

    python tools/probes/probe_response_composer.py
"""

from __future__ import annotations

import json
import sys
from typing import Any

import _common
from PySide6.QtCore import QPoint

FAILURES = 0


def _connector_gaps(composer: Any) -> list[int]:
    """Horizontal room for each connector, in composer coordinates."""
    from PySide6.QtGui import QTextCursor

    gaps = []
    editor = composer._letter_edit
    for card, sid, _category in composer._arrows._links:
        x1 = card.mapTo(composer, QPoint(0, card.height() // 2)).x()
        cursor = QTextCursor(editor.document())
        cursor.setPosition(editor.section_start(sid))
        rect = editor.cursorRect(cursor)
        x2 = (
            editor.viewport()
            .mapTo(composer, QPoint(editor.viewport().width(), rect.y() + rect.height() // 2))
            .x()
        )
        gaps.append(x1 - x2)
    return gaps


def _settle(app: Any, rounds: int = 3) -> None:
    for _ in range(rounds):
        app.processEvents()


def _check_narrow_layout(view: Any, composer: Any, report: Any, app: Any) -> None:
    """Both columns stay usable when the window is 960 px wide."""
    view.resize(960, 900)
    _settle(app)
    composer._sync_arrows()
    report.check(
        composer._letter_card.width() >= 420,
        "the letter keeps a readable width at 960",
        f"{composer._letter_card.width()} px",
    )
    report.check(
        composer._sidebar_card.geometry().right() <= composer.width(),
        "the sidebar fits inside the composer at 960",
        f"{composer._sidebar_card.geometry().right()} <= {composer.width()}",
    )
    gaps = _connector_gaps(composer)
    report.check(
        bool(gaps) and min(gaps) > 30,
        "connectors still have room at 960",
        str(gaps),
    )
    view.resize(1440, 980)
    _settle(app)
    composer._sync_arrows()


def _check_gap_anchor(app: Any, composer: Any, report: Any) -> None:
    """Collapse/expand at a section-boundary gap keeps the top char (dv-a2os)."""
    # Let that expand's settle loop disarm before repositioning by hand:
    # its polls would otherwise restore the old anchor over our setValue.
    from PySide6.QtTest import QTest

    for _ in range(600):
        if composer._anchor_bar is None:
            break
        QTest.qWait(10)
        app.processEvents()
    QTest.qWait(400)
    app.processEvents()

    # The toggle must also keep the reading position in the old dead
    # zones (dv-a2os): viewport top in a section-boundary margin gap.
    long_para = (
        "A paragraph long enough to wrap over several lines when the "
        "letter is narrow, so the column has real height. " * 4
    )
    composer.set_data(
        [
            {
                "id": f"s{i}",
                "kind": "metadata",
                "label": f"Field {i}",
                "field": f"Field {i}",
                "level": "required",
                "requirement": f"Field {i} is required",
                "message": long_para,
                "template": long_para,
                "default_message": long_para,
                "finding_key": f"s{i}",
                "disposition": "",
                "included": True,
            }
            for i in range(14)
        ],
        ruleset={"response_header": "Hello,\n\n" + long_para, "response_footer": "Thank you."},
        title="Composer probe",
        persistent_id="doi:10.5072/FK2/COMPOSER",
    )
    for _ in range(4):
        app.processEvents()
    scroll = composer._scroll_area()
    assert scroll is not None
    bar = scroll.verticalScrollBar()
    viewport = scroll.viewport()
    QTest.qWait(250)
    app.processEvents()
    gap_pos = composer._letter_edit.section_start("s5")
    assert gap_pos is not None
    gap_y = composer._doc_pos_y_in_viewport(int(gap_pos), viewport)
    assert gap_y is not None
    bar.setValue(bar.value() + int(gap_y) - 2)
    QTest.qWait(150)
    app.processEvents()
    anchor = composer._scroll_anchor()
    report.check(
        anchor is not None and isinstance(anchor[1], int),
        "gap anchor is a document char",
        f"anchor={anchor!r} bar={bar.value()}/{bar.maximum()} gapY={gap_y}",
    )
    assert anchor is not None
    assert isinstance(anchor[1], int)
    apos, ay = int(anchor[1]), int(anchor[2])
    composer._recommendations_collapse_btn.click()
    for _ in range(600):
        if composer._anchor_bar is None:
            break
        app.processEvents()
    for _ in range(30):
        app.processEvents()
    after_gap = composer._doc_pos_y_in_viewport(apos, viewport)
    report.check(
        after_gap is not None and abs(int(after_gap) - ay) <= 3,
        "collapse at a boundary gap keeps the top char (dv-a2os)",
        f"char@{apos} y {ay}->{after_gap} bar={bar.value()}/{bar.maximum()}",
    )
    composer._collapse_show.click()
    for _ in range(600):
        if composer._anchor_bar is None:
            break
        app.processEvents()
    for _ in range(30):
        app.processEvents()
    report.check(
        composer._sidebar_card.isVisible(), "expand restores the sidebar after the gap case"
    )


def main() -> int:
    global FAILURES
    app, cfg = _common.boot()
    report = _common.Report("Response composer")

    from ui.dataset import DatasetDetailView

    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/COMPOSER",
        "Composer probe",
        cached_metadata={"id": 1, "latestVersion": {"versionState": "DRAFT"}},
        cached_inventory=[],
    )
    view.resize(1440, 980)
    view.show()
    for _ in range(3):
        app.processEvents()

    view._completeness_full = [
        {
            "status": "incomplete",
            "level": "required",
            "rule_id": "title-presence",
            "field": "title",
            "requirement": "A title is required",
        },
        {
            "status": "incomplete",
            "level": "recommended",
            "rule_id": "description-present",
            "field": "description",
            "requirement": "A description is recommended",
        },
    ]
    view._refresh_response(force=True)
    view._show_response_page()
    for _ in range(4):
        app.processEvents()

    composer = view._response_composer
    sections = composer.sections()
    report.check(len(sections) >= 2, "finding sections built", f"{len(sections)}")
    report.check(all(s.get("field") for s in sections), "every section carries a field name")

    cards = list(composer._cards.values())
    report.check(len(cards) == len(sections), "one card per finding")
    report.check(
        sum(
            1
            for s in sections
            if s.get("included")
            and str(s.get("id") or "") in composer._letter_edit.section_ranges()
        )
        == sum(1 for s in sections if s.get("included")),
        "one letter section per included finding in the single document",
    )

    letter = composer._letter_card
    sidebar = composer._sidebar_card
    report.check(
        sidebar.geometry().left() > letter.geometry().left() + letter.width() // 2,
        "recommendations sit to the right of the letter",
        f"letter x={letter.geometry().left()} sidebar x={sidebar.geometry().left()}",
    )

    # The connector overlay draws one link per included finding.
    included = [s for s in sections if s.get("included")]
    report.check(
        len(composer._arrows._links) == len(included),
        "one connector per included finding",
        f"{len(composer._arrows._links)}",
    )
    report.check(composer._arrows.isVisibleTo(composer), "connector overlay is shown")
    gaps = _connector_gaps(composer)
    report.check(
        bool(gaps) and min(gaps) > 30,
        "every connector has room to draw",
        str(gaps),
    )

    # A narrower window keeps both columns usable and the arrows drawable.
    _check_narrow_layout(view, composer, report, app)

    # Switching a finding off drops its paragraph and the count.
    first = str(sections[0].get("id") or "")
    composer._on_card_toggled(first, False)
    for _ in range(2):
        app.processEvents()
    report.check(not sections[0].get("included"), "switch off excludes the finding")
    report.check(
        first not in composer._letter_edit.section_ranges(),
        "its section leaves the letter document",
    )
    report.check(
        str(sections[0].get("message") or "") not in composer._letter_edit.toPlainText()
        or not sections[0].get("message"),
        "its paragraph is gone from the surface",
        "",
    )

    # The working copy persists the letter and the switches.
    view._save_working_draft()
    state_path = view._response_state_path()
    report.check(state_path is not None and state_path.exists(), "working copy written")
    saved = json.loads(state_path.read_text(encoding="utf-8")) if state_path else {}
    report.check(
        saved.get("sections", {}).get(first, {}).get("included") is False,
        "the switch is part of the working copy",
    )

    # Toggling back on restores the section, then reload the copy from disk.
    composer._on_card_toggled(first, True)
    view._refresh_response(force=True)
    for _ in range(2):
        app.processEvents()
    report.check(view._load_working_draft() is True, "working copy reloads")

    # The letter text is the source of the export.
    text = composer.text()
    report.check(bool(text.strip()), "letter text is not empty", f"{len(text)} chars")

    # Reordering moves the section and persists the order.
    before = composer.section_order()
    if len(before) >= 2:
        composer.move_section(before[0], 1)
        after = composer.section_order()
        report.check(after[0] == before[1] and after[1] == before[0], "move down reorders")
        state = view._state()
        stored = state.get_response_order(view._pid) if state is not None else []
        report.check(stored[:2] == after[:2], "order persisted per dataset")

    # Filters hide the cards of other severities.
    composer.set_filter("error")
    visible = [c for c in cards if c.isVisible()]
    report.check(all(c._category == "error" for c in visible), "error filter keeps only errors")
    composer.set_filter("all")

    # Collapsing hands the width to the letter and offers the way back.
    composer.set_collapsed(True)
    for _ in range(2):
        app.processEvents()
    report.check(not composer._sidebar_card.isVisible(), "collapse hides the sidebar")
    report.check(composer._collapse_show.isVisible(), "collapse leaves an expand button")
    report.check(not composer._arrows.isVisible(), "no connectors while collapsed")
    composer.set_collapsed(False)
    for _ in range(2):
        app.processEvents()
    report.check(composer._sidebar_card.isVisible(), "expand brings the sidebar back")

    _check_gap_anchor(app, composer, report)

    # Reset returns a paragraph to its template text.
    sections = composer.sections()
    target = next((s for s in sections if s.get("default_message")), None)
    if target is not None:
        sid = str(target.get("id") or "")
        if sid in composer._letter_edit.section_ranges():
            composer._letter_edit.replace_range(sid, "A paragraph the curator rewrote.")
            for _ in range(2):
                app.processEvents()
        composer.reset_section(sid)
        report.check(
            target.get("message") == target.get("default_message"),
            "reset restores the template paragraph",
            str(target.get("message"))[:40],
        )
        # The reset refits the document; let the layout settle before the
        # screenshot, so the artifact shows the state a curator sees.
        for _ in range(3):
            app.processEvents()

    path = _common.save_artifact(view, "response_composer.png")
    print(f"  artifact: {path}")

    view.deleteLater()
    app.processEvents()
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
