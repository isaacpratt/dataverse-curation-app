"""The Response composer: cards, filters, switches, order, reset, arrows.

The composer is the Response page's working area — a letter on the left and
the findings sidebar on the right. These tests drive it directly, without a
dataset, a worker or a server: the sections are plain dicts in the shape
``curation.response_draft`` builds.
"""

from __future__ import annotations

from typing import Any

import pytest


def _section(
    sid: str,
    *,
    level: str = "required",
    kind: str = "metadata",
    field: str = "Title",
    message: str = "Please address the title.",
    included: bool = True,
) -> dict[str, Any]:
    return {
        "id": sid,
        "kind": kind,
        "label": field,
        "field": field,
        "level": level,
        "requirement": f"{field} is {level}",
        "message": message,
        "template": message,
        "default_message": message,
        "finding_key": sid,
        "disposition": "",
        "included": included,
    }


@pytest.fixture
def composer(qapp: Any) -> Any:
    from ui.dataset.response_composer import ResponseComposer

    widget = ResponseComposer()
    widget.set_data(
        [
            _section("title", level="required", message="A title is required."),
            _section(
                "description",
                level="recommended",
                field="Description",
                message="A description is recommended.",
            ),
            _section(
                "format",
                level="error",
                kind="filecheck",
                field="a.csv",
                message="a.csv is not a CSV table.",
            ),
            _section(
                "naming",
                level="warning",
                kind="filecheck",
                field="b.csv",
                message="b.csv has no README entry.",
            ),
        ],
        ruleset={"response_header": "Hello,", "response_footer": "Thank you."},
        title="A dataset",
        persistent_id="doi:10.5072/FK2/COMPOSER",
    )
    widget.resize(1100, 700)
    widget.show()
    for _ in range(3):
        qapp.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


def test_one_card_per_section_and_one_letter_surface(composer: Any) -> None:
    """One card per section; the letter is a single editor (dv-jc5i)."""
    from PySide6.QtWidgets import QTextEdit

    sections = composer.sections()
    assert len(composer._cards) == len(sections) == 4
    assert all(card is not None for card in composer._cards.values())
    editors = composer._letter_card.findChildren(QTextEdit)
    assert editors == [composer._letter_edit]
    ranges = composer._letter_edit.section_ranges()
    assert {str(s.get("id") or "") for s in sections} <= set(ranges)


def test_count_badge_reads_the_included_total(composer: Any) -> None:
    assert composer._count_badge.text() == "4 / 4 active"
    composer._on_card_toggled("title", False)
    assert composer._count_badge.text() == "3 / 4 active"


def test_card_carries_both_pills_and_the_field(composer: Any) -> None:
    card = composer._cards["format"]
    texts = [label.text() for label in card.findChildren(type(composer._count_badge))]
    assert "Error" in texts, texts
    assert "file check" in texts, texts


def test_switch_off_drops_the_paragraph_from_the_letter(composer: Any) -> None:
    composer._on_card_toggled("title", False)
    assert composer.sections()[0]["included"] is False
    assert "title" not in composer._letter_edit.section_ranges()
    assert "A title is required." not in composer._letter_edit.toPlainText()
    assert "A title is required." not in composer.text()
    composer._on_card_toggled("title", True)
    assert "A title is required." in composer.text()


def test_filters_hide_the_other_severities(composer: Any) -> None:
    composer.set_filter("error")
    visible = [sid for sid, card in composer._cards.items() if card.isVisible()]
    assert visible == ["format"]
    composer.set_filter("recommended")
    assert [sid for sid, card in composer._cards.items() if card.isVisible()] == ["description"]
    composer.set_filter("all")
    assert all(card.isVisible() for card in composer._cards.values())


def test_severity_filter_is_one_dropdown(composer: Any) -> None:
    """The three rows of filter buttons became one menu (dv-8n0q)."""
    from PySide6.QtWidgets import QComboBox, QPushButton

    assert isinstance(composer._filter_combo, QComboBox)
    assert not hasattr(composer, "_filter_buttons")
    labels = [composer._filter_combo.itemText(i) for i in range(composer._filter_combo.count())]
    assert labels == [
        "All",
        "Errors",
        "Warnings",
        "Incomplete — required",
        "Incomplete — recommended",
    ]
    # No filter button survives in the sidebar.
    sidebar = composer._sidebar_card
    assert not any(
        isinstance(btn, QPushButton) and btn.text() in labels
        for btn in sidebar.findChildren(QPushButton)
    )
    composer._filter_combo.setCurrentIndex(composer._filter_combo.findData("warning"))
    assert [sid for sid, card in composer._cards.items() if card.isVisible()] == ["naming"]
    assert composer._filter == "warning"


def test_letter_chips_are_part_of_the_text(composer: Any) -> None:
    """Chips and the section header ride in the letter document (dv-u24z)."""
    from PySide6.QtGui import QTextCursor

    editor = composer._letter_edit
    start, end = editor.section_ranges()["format"]
    text = editor.toPlainText()[start:end]
    assert text.splitlines()[0] == "Error · file check · a.csv"
    assert "a.csv is not a CSV table." in text
    # The paragraph alone is what the section stores.
    assert editor.section_message("format") == "a.csv is not a CSV table."
    # A selection covering the section includes the chips.
    cursor = QTextCursor(editor.document())
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    assert "Error · file check · a.csv" in editor.textCursor().selectedText().replace(
        "\u2029", "\n"
    )


def test_copy_carries_the_chips_and_headers(composer: Any) -> None:
    md = composer.text()
    assert "**Error:** file check · a.csv — a.csv is not a CSV table." in md
    assert "**Required:** metadata · Title" in md


def test_editing_the_lead_line_leaves_the_curator_text_alone(composer: Any) -> None:
    """A rebuild must not re-add chips over a first line the curator wrote (dv-u24z)."""
    from PySide6.QtGui import QTextCursor

    editor = composer._letter_edit
    start, end = editor.section_ranges()["title"]
    cursor = QTextCursor(editor.document())
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    cursor.insertText("Note to the depositor\nA rewritten paragraph.")
    # The theme switch rebuilds the inline chip formats through this hook.
    editor._apply_lead_formats()
    new_start, new_end = editor.section_ranges()["title"]
    assert editor.toPlainText()[new_start:new_end] == (
        "Note to the depositor\nA rewritten paragraph."
    )
    assert composer.sections()[0]["message"] == "Note to the depositor\nA rewritten paragraph."
    # Reset is the explicit way back to the chip line and the default text.
    composer.reset_section("title")
    assert (
        editor.toPlainText()[editor.section_start("title") :]
        .splitlines()[0]
        .startswith("Required · metadata · Title")
    )
    assert composer.sections()[0]["message"] == "A title is required."


def test_letter_selection_uses_themed_ink(composer: Any) -> None:
    """Both halves of the selection come from the role table (dv-y72w)."""
    from ui.theme import role

    sheet = composer._letter_edit.styleSheet()
    assert f"selection-background-color: {role('ACCENT_TINT')}" in sheet
    assert f"selection-color: {role('TEXT_PRIMARY')}" in sheet


def test_letter_sections_are_a_light_wash_that_linking_raises(composer: Any) -> None:
    """The tint is a wash, and linking raises it like a recommendation card (dv-sddk)."""
    editor = composer._letter_edit

    def _alpha(section_id: str) -> float:
        block = editor.document().findBlock(editor.section_start(section_id))
        return float(block.blockFormat().background().color().alphaF())

    assert _alpha("format") == pytest.approx(0.32, abs=0.02)
    composer._set_active("format")
    assert _alpha("format") == pytest.approx(0.72, abs=0.02)
    assert _alpha("title") == pytest.approx(0.32, abs=0.02)
    composer._set_active(None)
    assert _alpha("format") == pytest.approx(0.32, abs=0.02)


def test_up_and_down_move_a_section(composer: Any) -> None:
    order = composer.section_order()
    composer.move_section(order[0], 1)
    assert composer.section_order()[:2] == [order[1], order[0]]
    # The first card can no longer go up, the last one can no longer go down.
    first = composer._cards[composer.section_order()[0]]
    up = next(
        button
        for button in first.findChildren(type(first._reset))
        if button.accessibleName() == "Move up"
    )
    assert not up.isEnabled()


def test_reset_restores_one_paragraph_and_reports_edits(composer: Any) -> None:
    composer._letter_edit.replace_range("description", "A paragraph the curator rewrote.")
    assert composer.sections()[1]["message"].startswith("A paragraph")
    assert composer._cards["description"]._reset.isVisible()
    composer.reset_section("description")
    assert composer.sections()[1]["message"] == composer.sections()[1]["default_message"]
    assert not composer._cards["description"]._reset.isVisible()


def test_reset_templates_restores_every_paragraph(composer: Any) -> None:
    for section in composer.sections():
        section["message"] = "Rewritten."
    composer.reset_templates()
    assert all(s["message"] == s["default_message"] for s in composer.sections())


def test_letter_is_header_paragraphs_footer(composer: Any) -> None:
    text = composer.text()
    assert text.startswith("Hello,")
    assert text.rstrip().endswith("Thank you.")


def test_saved_state_round_trips_through_a_rebuild(composer: Any) -> None:
    composer._on_card_toggled("naming", False)
    composer._letter_edit.replace_range("title", "An edited opening paragraph.")
    state = composer.saved_state()
    assert state["sections"]["title"]["message"] == "An edited opening paragraph."
    assert state["sections"]["naming"]["included"] is False

    composer.set_data(
        [_section("title"), _section("naming", level="warning", kind="filecheck")],
        ruleset={"response_header": "Hello,", "response_footer": "Thank you."},
        title="A dataset",
        persistent_id="doi:10.5072/FK2/COMPOSER",
    )
    assert composer.apply_saved_state(state) is True
    assert composer.sections()[0]["message"] == "An edited opening paragraph."
    assert composer.sections()[1]["included"] is False


def test_apply_saved_state_ignores_junk(composer: Any) -> None:
    assert composer.apply_saved_state("not a dict") is False
    assert composer.apply_saved_state({"sections": "nope"}) is False


def test_one_connector_per_included_finding(composer: Any) -> None:
    assert len(composer._arrows._links) == 4
    composer._on_card_toggled("title", False)
    composer._update_arrow_links()
    assert len(composer._arrows._links) == 3


def test_connector_overlay_never_takes_the_mouse(composer: Any) -> None:
    from PySide6.QtCore import Qt

    assert composer._arrows.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def test_collapse_hides_the_sidebar_and_offers_the_way_back(composer: Any, qapp: Any) -> None:
    composer.set_collapsed(True)
    for _ in range(2):
        qapp.processEvents()
    assert not composer._sidebar_card.isVisible()
    assert composer._collapse_show.isVisible()
    assert composer._arrows._links == []
    composer.set_collapsed(False)
    for _ in range(2):
        qapp.processEvents()
    assert composer._sidebar_card.isVisible()
    assert len(composer._arrows._links) == 4


def test_link_highlights_switches_the_arrows_off(composer: Any, qapp: Any) -> None:
    composer.set_highlights(False)
    for _ in range(2):
        qapp.processEvents()
    assert not composer._arrows.isVisible(), "the connectors hide with the toggle"
    composer.set_highlights(True)
    for _ in range(2):
        qapp.processEvents()
    assert composer._arrows.isVisibleTo(composer)
    assert len(composer._arrows._links) == 4


def test_activating_a_card_links_card_and_letter_section(composer: Any) -> None:
    from PySide6.QtGui import QTextCursor

    composer._on_card_activated("title")
    assert composer._cards["title"]._linked is True
    assert composer._letter_edit.active_section() == "title"
    assert composer._arrows._active == "title"
    cursor = QTextCursor(composer._letter_edit.document())
    cursor.setPosition(composer._letter_edit.section_start("description") + 2)
    composer._letter_edit.setTextCursor(cursor)
    composer._on_letter_cursor_moved()
    assert composer._cards["description"]._linked is True
    assert composer._cards["title"]._linked is False
    assert composer._letter_edit.active_section() == "description"


def test_empty_letter_explains_itself(qapp: Any) -> None:
    """Two empty letters share the block; waiting for metadata is a caption."""
    from ui.dataset.response_composer import ResponseComposer

    widget = ResponseComposer()
    widget.set_waiting(True)
    # Loading is not an empty state: it says what is happening.
    assert widget._waiting_hint.isVisibleTo(widget)
    assert not widget._empty.isVisibleTo(widget)
    assert "metadata" in widget._waiting_hint.text()

    widget.set_data([], ruleset={})
    assert widget._empty.isVisibleTo(widget)
    assert not widget._waiting_hint.isVisibleTo(widget)
    assert "nothing to ask" in widget._empty.body_label.text()

    widget.set_data([_section("title")], ruleset={})
    assert not widget._empty.isVisibleTo(widget)

    widget._on_card_toggled("title", False)
    assert widget._empty.isVisibleTo(widget)
    assert "Switch one on" in widget._empty.body_label.text()
    widget.deleteLater()
    qapp.processEvents()


def test_dirty_marker_follows_the_page(composer: Any) -> None:
    composer.set_dirty(True)
    assert composer._dirty_lbl.text() == "Edited"
    composer.set_dirty(False)
    assert composer._dirty_lbl.text() == ""


def test_auto_text_grows_with_its_paragraph(qapp: Any) -> None:
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from ui.dataset.response_findings import AutoText

    host = QWidget()
    host.resize(400, 200)
    lay = QVBoxLayout(host)
    field = AutoText("One short line.")
    lay.addWidget(field)
    host.show()
    for _ in range(3):
        qapp.processEvents()
    short = field.height()
    field.setPlainText("A much longer paragraph, wrapped over several lines. " * 6)
    for _ in range(3):
        qapp.processEvents()
    assert field.height() > short, "the editor must fit its wrapped text"
    host.close()
    host.deleteLater()
    qapp.processEvents()


def test_rows_are_never_shown_as_top_level_windows(qapp: Any) -> None:
    """The letter editor must never be shown parentless (dv-9kbg).

    A parentless editor shown first paints for one frame as a top-level
    window at the default geometry - the flicker seen when the Response page
    opens. Rebuilding the letter must never produce a top-level editor: the
    widget is created once, parented in the letter card, and only its
    document is rebuilt.
    """
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget

    from ui.dataset.response_composer import ResponseComposer

    tops: list[int] = []

    class _Watch(QObject):
        def eventFilter(self, obj: QObject, event: QEvent) -> bool:
            if (
                event.type() == QEvent.Type.Show
                and isinstance(obj, QWidget)
                and type(obj).__name__ == "LetterEditor"
                and obj.parentWidget() is None
            ):
                tops.append(id(obj))
            return False

    watch = _Watch()
    qapp.installEventFilter(watch)
    widget = ResponseComposer()
    try:
        widget.set_data(
            [
                _section("title", message="A title is required."),
                _section("description", field="Description", message="Add a description."),
                _section("format", kind="filecheck", field="a.csv", message="a.csv is bad."),
            ],
            ruleset={"response_header": "Hello,", "response_footer": "Thank you."},
            title="A dataset",
            persistent_id="doi:10.5072/FK2/COMPOSER",
        )
        widget.resize(1100, 700)
        widget.show()
        for _ in range(3):
            qapp.processEvents()
        # Rebuild as a re-run does.
        for _ in range(3):
            widget._rebuild_letter()
            for _ in range(3):
                qapp.processEvents()
        assert tops == [], f"{len(tops)} editor(s) were shown as top-level windows"
    finally:
        qapp.removeEventFilter(watch)
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


def test_collapse_keeps_the_anchored_row_at_the_viewport_top(qapp: Any) -> None:
    """Hiding the findings column must not move the letter (dv-8l9j).

    Hiding the column widens the letter and rewraps every paragraph, which
    changes row heights for several event-loop turns. The row that was at the
    top of the viewport must still be there once the reflow settles.
    """
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QScrollArea

    from ui.dataset.response_composer import ResponseComposer

    sections = [
        _section(
            f"s{index}",
            field=f"Field {index}",
            message=(
                "A paragraph long enough to wrap over several lines when the "
                "letter is narrow, so the column has real height. " * 4
            ),
        )
        for index in range(14)
    ]
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    composer = ResponseComposer()
    try:
        composer.set_data(
            sections,
            ruleset={"response_header": "Hello,", "response_footer": "Thank you."},
            title="A dataset",
            persistent_id="doi:10.5072/FK2/COMPOSER",
        )
        scroll.setWidget(composer)
        scroll.resize(900, 520)
        scroll.show()
        for _ in range(5):
            qapp.processEvents()
        bar = scroll.verticalScrollBar()
        target = "s7"
        viewport = scroll.viewport()
        # Put the target section's lead line at the viewport's top.
        bar.setValue(bar.value() + _section_y(composer, target, viewport))
        QTest.qWait(50)
        anchor = composer._scroll_anchor()
        assert anchor is not None
        # The anchor names the character at the viewport top (dv-a2os);
        # with the lead line exactly at the top that character sits in
        # the target section's lead line.
        assert composer._letter_edit.section_at_position(int(anchor[1])) == target
        anchored = target
        composer.set_collapsed(True)
        # Wait for the reflow and the re-anchor to settle: the row must be
        # back at the viewport top and stay there. A fixed wait cannot do
        # this, because the reflow spans several event-loop turns and the
        # settle loop re-anchors on its own timer.
        at_top = False
        for _ in range(500):
            y = _section_y(composer, anchored, scroll.viewport())
            if abs(y) > 2:
                at_top = False
            elif at_top:
                break
            else:
                at_top = True
            QTest.qWait(10)
            qapp.processEvents()
        y = _section_y(composer, anchored, scroll.viewport())
        assert abs(y) <= 2, f"anchored section moved {y}px after collapsing"
        # Expanding again (the letter narrows, rows above the anchor grow)
        # must restore the same row to the top just as exactly.
        composer.set_collapsed(False)
        at_top = False
        for _ in range(500):
            y = _section_y(composer, anchored, scroll.viewport())
            if abs(y) > 2:
                at_top = False
            elif at_top:
                break
            else:
                at_top = True
            QTest.qWait(10)
            qapp.processEvents()
        y = _section_y(composer, anchored, scroll.viewport())
        assert abs(y) <= 2, f"anchored section moved {y}px after expanding"
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def _section_y(composer: Any, section_id: str, viewport: Any) -> int:
    """Viewport y of a section's lead line (asserts the section is laid out)."""
    y = composer._section_top_in_viewport(section_id, viewport)
    assert y is not None
    return int(y)


def _char_y(composer: Any, position: int, viewport: Any) -> int:
    """Viewport y of a document character's line top (independent measure)."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QTextCursor

    editor = composer._letter_edit
    cursor = QTextCursor(editor.document())
    cursor.setPosition(position)
    rect = editor.cursorRect(cursor)
    return int(editor.viewport().mapTo(viewport, QPoint(0, rect.y())).y())


def _wait_settle_done(qapp: Any, composer: Any) -> None:
    """Wait for the toggle's settle loop to disarm, then outlast any late frame.

    The previous helper stopped as soon as the measured position looked
    right for 50 ms — which happens *during* the settle loop, whose
    polls restore every 16 ms, so it could pass before the final rewrap
    frame landed (dv-a2os). Waiting for disarm plus a grace period
    asserts the position that stays.
    """
    from PySide6.QtTest import QTest

    for _ in range(600):
        if composer._anchor_bar is None:
            break
        QTest.qWait(10)
        qapp.processEvents()
    QTest.qWait(400)
    qapp.processEvents()


def _long_sections() -> list[dict[str, Any]]:
    return [
        _section(
            f"s{index}",
            field=f"Field {index}",
            message=(
                "A paragraph long enough to wrap over several lines when the "
                "letter is narrow, so the column has real height. " * 4
            ),
        )
        for index in range(14)
    ]


_RULESET = {"response_header": "Hello,", "response_footer": "Thank you."}


def test_collapse_and_expand_preserve_a_mid_row_scroll_offset(qapp: Any) -> None:
    """A row cut off by the viewport top must stay cut off by the same amount.

    The anchored-row test above places its row exactly at y=0, which
    masked the real defect (dv-qcjj): ``_restore_scroll`` snapped the
    anchor to y=0, so a natural mid-row scroll (row top 37px above the
    viewport) jumped down by exactly that offset on collapse. The
    settle loop also exited after one unchanged poll, before the
    deferred rewrap landed. Both directions must restore the anchored
    character at the viewport top to its captured offset (dv-a2os: the
    character, not the section lead — the lead-to-character distance
    itself rewraps).
    """
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QScrollArea

    from ui.dataset.response_composer import ResponseComposer

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    composer = ResponseComposer()
    try:
        composer.set_data(
            _long_sections(),
            ruleset=_RULESET,
            title="A dataset",
            persistent_id="doi:10.5072/FK2/COMPOSER",
        )
        scroll.setWidget(composer)
        scroll.resize(900, 520)
        scroll.show()
        for _ in range(5):
            qapp.processEvents()
        QTest.qWait(50)
        bar = scroll.verticalScrollBar()
        target = "s7"
        viewport = scroll.viewport()

        def get_y() -> int:
            return _section_y(composer, target, viewport)

        # Natural mid-section position: the section straddles the viewport top.
        bar.setValue(bar.value() + get_y() + 37)
        QTest.qWait(50)
        qapp.processEvents()
        assert get_y() == -37
        anchor = composer._scroll_anchor()
        assert anchor is not None
        assert composer._letter_edit.section_at_position(int(anchor[1])) == target
        anchor_pos, anchor_y = int(anchor[1]), int(anchor[2])

        composer._recommendations_collapse_btn.click()
        _wait_settle_done(qapp, composer)
        y = _char_y(composer, anchor_pos, viewport)
        assert abs(y - anchor_y) <= 2, (
            f"collapse moved the anchor char to y={y} (bar={bar.value()})"
        )

        anchor2 = composer._scroll_anchor()
        assert anchor2 is not None
        assert isinstance(anchor2[1], int)
        composer._collapse_show.click()
        _wait_settle_done(qapp, composer)
        y = _char_y(composer, int(anchor2[1]), viewport)
        assert abs(y - int(anchor2[2])) <= 2, (
            f"expand moved the anchor char to y={y} (bar={bar.value()})"
        )
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def test_response_page_collapse_preserves_the_anchor_offset_in_the_real_page(
    qapp: Any, tmp_path: Any
) -> None:
    """The same anchoring, on the real DatasetDetailView Response page.

    The bare-scroll harness reflows on a different tick than the real
    page (``DetailResponseScroll`` inside the stacked pages, assessment
    card below the composer), which is why the #63 fix passed there and
    still jumped in the app (dv-qcjj). Measured on the base code this
    landed at y=0 after collapse and y=+112 after expand.
    """
    from PySide6.QtTest import QTest

    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/ANCHOR",
        "A dataset",
        cached_metadata={"id": 1},
        cached_inventory=[],
    )
    try:
        view.resize(1400, 900)
        view.show()
        for _ in range(10):
            qapp.processEvents()
        view._show_response_page()
        composer = view._response_composer
        composer.set_data(
            _long_sections(),
            ruleset=_RULESET,
            title="A dataset",
            persistent_id="doi:10.5072/FK2/ANCHOR",
        )
        for _ in range(10):
            qapp.processEvents()
        QTest.qWait(200)
        scroll = composer._scroll_area()
        assert scroll is not None
        assert scroll.objectName() == "DetailResponseScroll"
        bar = scroll.verticalScrollBar()
        viewport = scroll.viewport()
        target = "s7"

        def get_y() -> int:
            return _section_y(composer, target, viewport)

        # Natural top first (bar 0, top above the editor): toggling must
        # not scroll. Done before the anchored checks because those run a
        # settle loop for a few hundred ms, which would (correctly)
        # restore its anchor over a manual bar.setValue(0).
        assert bar.value() == 0
        top_anchor = composer._scroll_anchor()
        assert top_anchor is not None
        assert top_anchor[1] is None, "above-editor bar anchor"
        composer._recommendations_collapse_btn.click()
        _wait_settle_done(qapp, composer)
        assert bar.value() == 0, f"collapse at natural top scrolled to {bar.value()}"
        composer._collapse_show.click()
        _wait_settle_done(qapp, composer)
        assert bar.value() == 0, f"expand at natural top scrolled to {bar.value()}"
        assert not composer.is_collapsed()

        bar.setValue(bar.value() + get_y() + 37)
        QTest.qWait(100)
        qapp.processEvents()
        assert get_y() == -37
        anchor = composer._scroll_anchor()
        assert anchor is not None
        assert composer._letter_edit.section_at_position(int(anchor[1])) == target
        anchor_pos, anchor_y = int(anchor[1]), int(anchor[2])

        composer._recommendations_collapse_btn.click()
        _wait_settle_done(qapp, composer)
        y = _char_y(composer, anchor_pos, viewport)
        assert abs(y - anchor_y) <= 2, (
            f"collapse moved the anchor char to y={y} (bar={bar.value()})"
        )

        anchor2 = composer._scroll_anchor()
        assert anchor2 is not None
        assert isinstance(anchor2[1], int)
        composer._collapse_show.click()
        _wait_settle_done(qapp, composer)
        y = _char_y(composer, int(anchor2[1]), viewport)
        assert abs(y - int(anchor2[2])) <= 2, (
            f"expand moved the anchor char to y={y} (bar={bar.value()})"
        )
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


def _mid_row_harness(qapp: Any, row_id: str = "s7") -> tuple[Any, Any, Any, Any, Any]:
    """Bare composer scrolled so ``row_id`` straddles the viewport top at y=-37."""
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QScrollArea

    from ui.dataset.response_composer import ResponseComposer

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    composer = ResponseComposer()
    composer.set_data(
        _long_sections(),
        ruleset=_RULESET,
        title="A dataset",
        persistent_id="doi:10.5072/FK2/COMPOSER",
    )
    scroll.setWidget(composer)
    scroll.resize(900, 520)
    scroll.show()
    for _ in range(5):
        qapp.processEvents()
    QTest.qWait(50)
    bar = scroll.verticalScrollBar()
    target = row_id
    viewport = scroll.viewport()
    bar.setValue(bar.value() + _section_y(composer, target, viewport) + 37)
    QTest.qWait(50)
    qapp.processEvents()
    return scroll, composer, bar, target, viewport


def _wait_ms(qapp: Any, ms: int) -> None:
    from PySide6.QtTest import QTest

    for _ in range(ms // 10):
        QTest.qWait(10)
        qapp.processEvents()


def _row_y(composer: Any, section_id: str, viewport: Any) -> int:
    """Viewport y of a section's lead line in the one letter document."""
    return _section_y(composer, section_id, viewport)


def test_wheel_scroll_during_settle_cancels_the_anchor(qapp: Any) -> None:
    """A wheel scroll in the settle window wins over the anchor (dv-y1kg).

    Row s4 (not s7) keeps the bar well inside both the expanded and the
    collapsed ranges, so Qt's own maximum clamp after the shrink cannot
    masquerade as a restore. The assertion is on the scrollbar value —
    the row's y still moves with the collapse rewrap itself.
    """
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    scroll, composer, bar, target, viewport = _mid_row_harness(qapp, "s4")
    try:
        before = bar.value()
        composer._recommendations_collapse_btn.click()
        event = QWheelEvent(
            QPointF(20, 20),
            QPointF(20, 20),
            QPoint(0, 0),
            QPoint(0, 360),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(viewport, event)
        qapp.processEvents()
        user_bar = bar.value()
        assert user_bar != before, "the wheel event must actually scroll"
        _wait_ms(qapp, 800)
        assert bar.value() == user_bar, (
            f"settle pulled the wheel scroll back: bar {user_bar} -> {bar.value()}"
        )
        assert abs(_row_y(composer, target, viewport) + 37) > 2, (
            "anchor offset must not be restored"
        )
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def test_slider_press_during_settle_cancels_the_anchor(qapp: Any) -> None:
    """Grabbing the scrollbar thumb in the settle window cancels (dv-y1kg)."""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    scroll, composer, bar, target, viewport = _mid_row_harness(qapp, "s4")
    try:
        composer._recommendations_collapse_btn.click()
        span = bar.maximum() - bar.minimum()
        handle_h = max(1, round(bar.pageStep() * bar.height() / (span + bar.pageStep())))
        travel = max(1, bar.height() - handle_h)
        thumb_top = round((bar.value() - bar.minimum()) * travel / max(1, span))
        press_at = QPoint(bar.width() // 2, thumb_top + handle_h // 2)
        QTest.mousePress(bar, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, press_at)
        QTest.mouseMove(bar, press_at + QPoint(0, 40))
        QTest.mouseRelease(
            bar,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
            press_at + QPoint(0, 40),
        )
        qapp.processEvents()
        user_bar = bar.value()
        _wait_ms(qapp, 800)
        assert bar.value() == user_bar, (
            f"settle pulled the scrollbar drag back: bar {user_bar} -> {bar.value()}"
        )
        assert abs(_row_y(composer, target, viewport) + 37) > 2, (
            "anchor offset must not be restored"
        )
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def test_keyboard_scroll_during_settle_cancels_the_anchor(qapp: Any) -> None:
    """PageUp on the scrollbar in the settle window cancels (dv-y1kg)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    scroll, composer, bar, target, viewport = _mid_row_harness(qapp, "s4")
    try:
        composer._recommendations_collapse_btn.click()
        bar.setFocus()
        QTest.keyClick(bar, Qt.Key.Key_PageUp)
        qapp.processEvents()
        user_bar = bar.value()
        _wait_ms(qapp, 800)
        assert bar.value() == user_bar, (
            f"settle pulled the keyboard scroll back: bar {user_bar} -> {bar.value()}"
        )
        assert abs(_row_y(composer, target, viewport) + 37) > 2, (
            "anchor offset must not be restored"
        )
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def test_non_scroll_click_does_not_cancel_the_anchor(qapp: Any) -> None:
    """Clicking the letter (not scrolling) must not cancel the anchor (dv-y1kg)."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    scroll, composer, bar, _target, viewport = _mid_row_harness(qapp)
    try:
        anchor = composer._scroll_anchor()
        assert anchor is not None
        assert isinstance(anchor[1], int)
        anchor_pos, anchor_y = int(anchor[1]), int(anchor[2])
        composer._recommendations_collapse_btn.click()
        QTest.mouseClick(composer._letter_edit.viewport(), Qt.MouseButton.LeftButton)
        _wait_settle_done(qapp, composer)
        y = _char_y(composer, anchor_pos, viewport)
        assert abs(y - anchor_y) <= 2, (
            f"a plain click cancelled the anchor (y={y}, bar={bar.value()})"
        )
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def test_collapse_with_natural_top_keeps_the_scroll_position(qapp: Any) -> None:
    """With the viewport top above the first row, toggling must not scroll.

    No row straddles the viewport top, so there is no anchor to restore:
    collapsing (and expanding again) must leave the scrollbar alone.
    """
    from PySide6.QtWidgets import QScrollArea

    from ui.dataset.response_composer import ResponseComposer

    sections = [
        _section(
            f"s{index}",
            field=f"Field {index}",
            message=(
                "A paragraph long enough to wrap over several lines when the "
                "letter is narrow, so the column has real height. " * 4
            ),
        )
        for index in range(14)
    ]
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    composer = ResponseComposer()
    try:
        composer.set_data(
            sections,
            ruleset={"response_header": "Hello,", "response_footer": "Thank you."},
            title="A dataset",
            persistent_id="doi:10.5072/FK2/COMPOSER",
        )
        scroll.setWidget(composer)
        scroll.resize(900, 520)
        scroll.show()
        for _ in range(5):
            qapp.processEvents()
        bar = scroll.verticalScrollBar()
        # Natural top: the viewport top is above the editor, so the
        # anchor is the bar-value anchor (dv-a2os).
        natural_anchor = composer._scroll_anchor()
        assert natural_anchor is not None
        assert natural_anchor[1] is None
        value = bar.value()
        composer.set_collapsed(True)
        _wait_settle_done(qapp, composer)
        assert bar.value() == value, f"collapse moved the scroll from {value} to {bar.value()}"
        composer.set_collapsed(False)
        _wait_settle_done(qapp, composer)
        assert bar.value() == value, f"expand moved the scroll from {value} to {bar.value()}"
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


# -- Top-content anchoring in the old dead zones (dv-a2os) -------------------


_LONG_HEADER = (
    "Dear depositor,\n\n"
    "Thank you for submitting this dataset for review. We have checked the "
    "record against the repository guidelines and found a number of items "
    "that need attention before the dataset can be published. The following "
    "list describes each issue in turn, with a short explanation of what "
    "we are asking you to change and why it matters for reuse.\n\n"
    "Please work through the items below, revise the metadata and files "
    "where requested, and then let us know once the changes are complete.\n\n"
    "Items to address:"
)


def _bare_harness(qapp: Any) -> tuple[Any, Any, Any, Any]:
    """Bare composer in a scroll area with a long multi-line header."""
    from PySide6.QtWidgets import QScrollArea

    from ui.dataset.response_composer import ResponseComposer

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    composer = ResponseComposer()
    composer.set_data(
        _long_sections(),
        ruleset={"response_header": _LONG_HEADER, "response_footer": "Thank you."},
        title="A dataset",
        persistent_id="doi:10.5072/FK2/COMPOSER",
    )
    scroll.setWidget(composer)
    scroll.resize(900, 520)
    scroll.show()
    for _ in range(5):
        qapp.processEvents()
    return scroll, composer, scroll.verticalScrollBar(), scroll.viewport()


def _scroll_char_to(qapp: Any, composer: Any, bar: Any, viewport: Any, pos: int, y: int) -> None:
    """Place document character ``pos`` at viewport ``y`` and let layout settle."""
    from PySide6.QtTest import QTest

    bar.setValue(bar.value() + _char_y(composer, pos, viewport) - y)
    QTest.qWait(80)
    qapp.processEvents()


def _assert_toggle_preserves_anchor_char(qapp: Any, composer: Any, viewport: Any) -> None:
    """Collapse then expand: the character at the top keeps its viewport y."""
    anchor = composer._scroll_anchor()
    assert anchor is not None, f"no document anchor: {anchor!r}"
    assert isinstance(anchor[1], int), f"no document anchor: {anchor!r}"
    pos, y = int(anchor[1]), int(anchor[2])
    composer._recommendations_collapse_btn.click()
    _wait_settle_done(qapp, composer)
    after = _char_y(composer, pos, viewport)
    assert abs(after - y) <= 2, f"collapse drifted the top char {y} -> {after}"
    anchor2 = composer._scroll_anchor()
    assert anchor2 is not None
    assert isinstance(anchor2[1], int)
    pos2, y2 = int(anchor2[1]), int(anchor2[2])
    composer._collapse_show.click()
    _wait_settle_done(qapp, composer)
    after2 = _char_y(composer, pos2, viewport)
    assert abs(after2 - y2) <= 2, f"expand drifted the top char {y2} -> {after2}"


def test_collapse_preserves_the_top_char_inside_the_header(qapp: Any) -> None:
    """Viewport top inside the letter header (above the first section).

    The lead-line anchor returned None here, so the toggle kept the bar
    value while the header rewrapped shorter above the top (dv-a2os,
    measured −32 px at 1440x900 with a long header).
    """
    scroll, composer, bar, viewport = _bare_harness(qapp)
    try:
        # Top inside the header: first section's lead 120 px below the top.
        bar.setValue(bar.value() + _section_y(composer, "s0", viewport) - 120)
        _wait_ms(qapp, 80)
        _assert_toggle_preserves_anchor_char(qapp, composer, viewport)
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def test_collapse_preserves_the_top_char_at_a_section_boundary_gap(qapp: Any) -> None:
    """Viewport top in the margin gap just above a section's lead line.

    On the old span test the previous section ended at −4 and this one
    started at +2, so no section straddled the top and no anchor was
    taken (dv-a2os, measured −128 px drift at a mid-letter gap).
    """
    scroll, composer, bar, viewport = _bare_harness(qapp)
    try:
        start = composer._letter_edit.section_start("s5")
        assert start is not None
        _scroll_char_to(qapp, composer, bar, viewport, int(start), 2)
        _assert_toggle_preserves_anchor_char(qapp, composer, viewport)
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def test_collapse_preserves_a_deep_mid_section_top_char(qapp: Any) -> None:
    """Viewport top deep inside a section's paragraph.

    The lead-line anchor preserved the lead, but the top line drifts by
    the rewrap between lead and top char (dv-a2os).
    """
    scroll, composer, bar, viewport = _bare_harness(qapp)
    try:
        end = composer._letter_edit.section_end("s7")
        assert end is not None
        # A character near the end of s7's paragraph: far below its lead.
        _scroll_char_to(qapp, composer, bar, viewport, int(end) - 12, -37)
        _assert_toggle_preserves_anchor_char(qapp, composer, viewport)
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def test_collapse_at_the_bottom_stays_pinned_to_the_bottom(qapp: Any) -> None:
    """Scrolled fully down, a toggle keeps the bar at the new maximum."""
    scroll, composer, bar, _viewport = _bare_harness(qapp)
    try:
        bar.setValue(bar.maximum())
        _wait_ms(qapp, 80)
        composer._recommendations_collapse_btn.click()
        _wait_settle_done(qapp, composer)
        assert bar.value() == bar.maximum(), "collapse unpinned the bottom"
        composer._collapse_show.click()
        _wait_settle_done(qapp, composer)
        assert bar.value() == bar.maximum(), "expand unpinned the bottom"
    finally:
        scroll.close()
        scroll.deleteLater()
        qapp.processEvents()


def test_response_page_collapse_preserves_top_char_in_header_and_gap(
    qapp: Any, tmp_path: Any
) -> None:
    """The dead-zone anchors on the real Response page at 1440x900 (dv-a2os)."""
    from PySide6.QtTest import QTest

    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(
        cfg,
        "doi:10.5072/FK2/ANCHORZONES",
        "A dataset",
        cached_metadata={"id": 1},
        cached_inventory=[],
    )
    try:
        view.resize(1440, 900)
        view.show()
        for _ in range(10):
            qapp.processEvents()
        view._show_response_page()
        composer = view._response_composer
        composer.set_data(
            _long_sections(),
            ruleset={"response_header": _LONG_HEADER, "response_footer": "Thank you."},
            title="A dataset",
            persistent_id="doi:10.5072/FK2/ANCHORZONES",
        )
        for _ in range(10):
            qapp.processEvents()
        QTest.qWait(250)
        scroll = composer._scroll_area()
        assert scroll is not None
        assert scroll.objectName() == "DetailResponseScroll"
        bar = scroll.verticalScrollBar()
        viewport = scroll.viewport()

        # Header zone: first section's lead 120 px below the top.
        bar.setValue(bar.value() + _section_y(composer, "s0", viewport) - 120)
        QTest.qWait(100)
        qapp.processEvents()
        _assert_toggle_preserves_anchor_char(qapp, composer, viewport)

        # Boundary gap: s5's lead character 2 px below the top.
        start = composer._letter_edit.section_start("s5")
        assert start is not None
        _scroll_char_to(qapp, composer, bar, viewport, int(start), 2)
        _assert_toggle_preserves_anchor_char(qapp, composer, viewport)

        # Deep in s7's paragraph.
        end = composer._letter_edit.section_end("s7")
        assert end is not None
        _scroll_char_to(qapp, composer, bar, viewport, int(end) - 12, -37)
        _assert_toggle_preserves_anchor_char(qapp, composer, viewport)
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


# -- Response card polish (dv-mxx5) ------------------------------------------


def _button_by_text(root: Any, text: str) -> Any:
    from PySide6.QtWidgets import QPushButton

    for button in root.findChildren(QPushButton):
        if button.text() == text:
            return button
    raise AssertionError(f"no button {text!r} under {root!r}")


def test_regenerate_uses_the_standard_button_face(composer: Any) -> None:
    """Regenerate is a standard secondary md button, not a ghost sm (dv-mxx5)."""
    from ui.theme import button_qss
    from ui.widgets import BUTTON_HEIGHTS, AppButton

    regen = _button_by_text(composer._letter_footer, "Regenerate")
    assert isinstance(regen, AppButton)
    assert regen.objectName() == "SecondaryButton"
    assert regen.height() == BUTTON_HEIGHTS["md"]
    assert regen.styleSheet() == button_qss("secondary", selector="QPushButton")
    assert regen.toolTip()
    # Behaviour is the old behaviour: the click still asks for a rebuild.
    seen: list[bool] = []
    composer.regenerate_requested.connect(lambda: seen.append(True))
    regen.click()
    assert seen == [True]


def test_letter_footer_is_the_shared_card_footer(composer: Any) -> None:
    """Draft footer == File checks footer construction, sheet and margins (dv-mxx5)."""
    from ui.theme import role
    from ui.widgets import make_card_footer

    reference, ref_layout = make_card_footer()
    footer = composer._letter_footer
    assert footer.parentWidget() is composer._letter_card
    assert footer.styleSheet() == reference.styleSheet()
    assert f"background: {role('SURFACE_PAGE')}" in footer.styleSheet()
    assert footer.layout().contentsMargins() == ref_layout.contentsMargins()
    # It is the card's last piece, below the body wrap, not a body row.
    outer = composer._letter_card.layout()
    assert outer.itemAt(outer.count() - 1).widget() is footer
    reference.deleteLater()


def test_recommendations_footer_holds_link_highlights_and_reset(composer: Any, qapp: Any) -> None:
    """Link highlights + Reset templates live in the card footer (dv-mxx5)."""
    from PySide6.QtWidgets import QLabel, QWidget

    footer = composer._recommendations_footer
    assert footer.parentWidget() is composer._sidebar_card
    outer = composer._sidebar_card.layout()
    assert outer.itemAt(outer.count() - 1).widget() is footer

    labels = [label.text() for label in footer.findChildren(QLabel)]
    assert "Link highlights" in labels
    assert footer.isAncestorOf(composer._highlights_toggle)

    reset = _button_by_text(footer, "Reset templates")
    assert reset.toolTip()
    # Neither control is in the card body any more.
    body_wrap = composer._sidebar_card.findChild(QWidget, "CardBodyWrap")
    assert body_wrap is not None
    assert not body_wrap.isAncestorOf(composer._highlights_toggle)
    assert not body_wrap.isAncestorOf(reset)

    # Behaviour preserved: the toggle still drives the arrows...
    composer._highlights_toggle.setChecked(False)
    for _ in range(2):
        qapp.processEvents()
    assert composer._highlights is False
    assert not composer._arrows.isVisible()
    composer._highlights_toggle.setChecked(True)
    for _ in range(2):
        qapp.processEvents()
    assert composer._highlights is True

    # ...and Reset templates still restores every paragraph.
    for section in composer.sections():
        section["message"] = "Rewritten."
    reset.click()
    assert all(s["message"] == s["default_message"] for s in composer.sections())


def test_header_hint_sits_right_of_the_info_button(composer: Any) -> None:
    """Literal 'Edit your message below.' beside the (i), one line (dv-mxx5)."""
    from PySide6.QtWidgets import QFrame, QLabel, QToolButton

    header = composer._letter_card.findChild(QFrame, "CardTopBar")
    assert header is not None
    hints = [
        label for label in header.findChildren(QLabel) if label.text() == "Edit your message below."
    ]
    assert len(hints) == 1
    hint = hints[0]
    info = header.findChild(QToolButton, "InfoTip")
    assert info is not None, "the header keeps its info button"
    assert info.toolTip(), "the info button keeps its help"
    lay = header.layout()
    assert lay.indexOf(info) < lay.indexOf(hint)
    # Immediately right: hint starts at or after the info button's right
    # edge, on the same row, and does not wrap onto a second line.
    assert hint.x() >= info.x() + info.width()
    assert hint.y() + hint.height() <= info.y() + info.height() + 4
    assert hint.height() <= info.height() + 8
    assert not hint.wordWrap()


def test_the_letter_surface_carries_the_single_grey_outline(composer: Any) -> None:
    """One light-grey outline around the whole letter, none per section (dv-mxx5/dv-jc5i/dv-yptv)."""
    from ui.theme import role

    border = f"border: 1px solid {role('BORDER_SUBTLE')}"
    editor = composer._letter_edit
    assert border in editor.styleSheet(), editor.styleSheet()
    carriers = [
        w
        for w in composer._letter_card.findChildren(type(composer._letter_card))
        if border in w.styleSheet()
    ]
    assert carriers == [editor]
    # The text fits the inset viewport: the fitted height covers the
    # whole document plus the border/padding chrome.
    height = editor.document().documentLayout().documentSize().height()
    assert editor.viewport().height() >= int(height), (
        f"editor clips its text: viewport {editor.viewport().height()} < document {height}"
    )


def test_card_footers_and_outline_repaint_in_dark(composer: Any, qapp: Any) -> None:
    """Footers and the editor outline follow a live switch to dark (dv-mxx5)."""
    from ui import theme
    from ui.theme import band_qss, role

    original = theme.ACTIVE_THEME
    expected = band_qss("SURFACE_PAGE", "SURFACE_SUBTLE", edge="top", theme="dark")
    try:
        theme.set_active_theme("dark")
        theme.apply_theme(qapp, "dark", retheme=True)
        for _ in range(5):
            qapp.processEvents()
        for footer in (composer._letter_footer, composer._recommendations_footer):
            assert footer.styleSheet() == expected, footer.styleSheet()
        edge = f"border: 1px solid {role('BORDER_SUBTLE', 'dark')}"
        assert edge in composer._letter_edit.styleSheet()
    finally:
        theme.set_active_theme(original)
        theme.apply_theme(qapp, original, retheme=True)
        for _ in range(5):
            qapp.processEvents()


# -- Rebuilds must not spawn top-level windows (dv-8ov8) ----------------------


def test_clear_layout_deletes_a_visible_child_without_unparenting_it(
    composer: Any, qapp: Any
) -> None:
    """Clearing a layout must delete a visible child in place (dv-8ov8).

    ``setParent(None)`` on a visible widget promotes it to a transient
    top-level window at the default geometry (the ~8 popups in the
    top-left on the Response tab) until deferred deletion runs.
    Hiding and deleting it in place removes it without a popup.
    The existing ``Show``-event watcher (dv-9kbg) cannot see this:
    an already-visible widget emits no new
    ``Show`` when it is unparented.
    """
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
    from shiboken6 import isValid

    host = QWidget()
    host.setObjectName("ClearLayoutHost")
    lay = QVBoxLayout(host)
    child = QWidget()
    child.setObjectName("ResponseLetterEditor")
    lay.addWidget(child)
    host.resize(400, 300)
    host.show()
    child.setVisible(True)
    for _ in range(3):
        qapp.processEvents()
    assert child.isVisible()
    child_id = id(child)
    try:
        composer._clear_layout(lay)
        assert lay.count() == 0
        # Immediately, before deferred deletion runs: a visible child
        # unparented by the clear is already a top-level window here -
        # that transient window is the reported popup. (Flushing
        # DeferredDelete first would delete it in both versions and
        # hide the bug.)
        tops_now = QApplication.topLevelWidgets()
        assert child_id not in {id(w) for w in tops_now}, (
            "the cleared visible child became a top-level window"
        )
        assert not child.isVisible(), "the cleared child still paints until deletion"
        for _ in range(3):
            qapp.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()
        assert not isValid(child), "the cleared visible child was not deleted"
        tops = QApplication.topLevelWidgets()
        assert child_id not in {id(w) for w in tops}
    finally:
        # Sweep a leaked top-level child (the pre-fix behaviour) so it
        # cannot pollute later tests in this worker.
        for w in list(QApplication.topLevelWidgets()):
            if isValid(w) and id(w) == child_id:
                w.deleteLater()
        host.close()
        host.deleteLater()
        qapp.processEvents()


def test_response_page_load_leaves_no_rebuilt_rows_or_cards_top_level(
    qapp: Any, tmp_path: Any
) -> None:
    """Opening Response rebuilds visible rows/cards without popups (dv-8ov8).

    The 8 included sections are synthesized through ``_completeness_full``
    (the shape ``_refresh_response`` consumes, as in
    ``test_section_states``) rather than the BDLPJF download cache: that
    cache lives outside the repo, so a fixture built on it would only run
    on one machine. The rebuild-while-visible sequence is the trace's:
    a first build while the Response page is hidden (metadata arrival),
    then ``_show_response_page`` switches to the page and rebuilds.
    """
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication
    from shiboken6 import isValid

    from curation.config import Config
    from ui.dataset import DatasetDetailView

    cfg = Config()
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(
        cfg,
        "doi:10.80240/FK2/BDLPJF",
        "Testing drafts",
        cached_metadata={"id": 1},
        cached_inventory=[],
    )
    try:
        view.resize(1400, 900)
        view.show()
        for _ in range(5):
            qapp.processEvents()
        view._completeness_full = [
            {
                "status": "incomplete",
                "level": "required",
                "rule_id": f"bdlpjf-rule-{index}",
                "field": f"Field {index}",
                "requirement": f"Field {index} is required",
            }
            for index in range(8)
        ]
        view._refresh_response(force=True)
        for _ in range(5):
            qapp.processEvents()
        composer = view._response_composer
        assert len(composer._letter_edit.section_ranges()) == 10  # 8 sections + header/footer
        assert len(composer._cards) == 8
        assert sum(1 for s in composer.sections() if s.get("included")) == 8

        view._show_response_page()
        # Immediately, before deferred deletion runs: rebuilt rows/cards
        # unparented by the clear are already visible top-level windows
        # here - those transient windows are the reported popups.
        # (Flushing DeferredDelete first would delete them in both
        # versions and hide the bug.)
        bad_now = [
            w
            for w in QApplication.topLevelWidgets()
            if w.objectName() in {"ResponseLetterEditor", "ResponseFindingCard"}
        ]
        assert bad_now == [], (
            f"{len(bad_now)} rebuilt row(s)/card(s) became top-level windows on load"
        )
        for _ in range(5):
            qapp.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()

        assert len(composer._letter_edit.section_ranges()) == 10
        assert len(composer._cards) == 8
        assert sum(1 for s in composer.sections() if s.get("included")) == 8
        bad = [
            w
            for w in QApplication.topLevelWidgets()
            if w.objectName() in {"ResponseLetterEditor", "ResponseFindingCard"}
        ]
        assert bad == [], f"{len(bad)} rebuilt row(s)/card(s) became top-level windows"
    finally:
        # Sweep leaked top-level rows/cards (the pre-fix behaviour) so
        # they cannot pollute later tests in this worker. The live rows
        # and cards are parented, so they are not top-level widgets.
        for w in list(QApplication.topLevelWidgets()):
            if isValid(w) and w.objectName() in {"ResponseLetterEditor", "ResponseFindingCard"}:
                w.deleteLater()
        view.close()
        view.deleteLater()
        qapp.processEvents()
