"""The Draft response letter is one text surface (dv-jc5i).

One editor/document holds the header, every included section (lead line +
paragraph) and the footer, under a single grey outline, so a drag-selection
runs continuously across section boundaries. Section-scoped behaviour
underneath (per-section edits, refresh reapplication by section id,
working-copy state, export text, Link highlights) is unchanged.
"""

from __future__ import annotations

import itertools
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


def _fresh_sections() -> list[dict[str, Any]]:
    return [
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
    ]


_RULESET = {"response_header": "Hello,", "response_footer": "Thank you."}


@pytest.fixture
def composer(qapp: Any) -> Any:
    from ui.dataset.response_composer import ResponseComposer

    widget = ResponseComposer()
    widget.set_data(
        _fresh_sections(),
        ruleset=dict(_RULESET),
        title="A dataset",
        persistent_id="doi:10.5072/FK2/SURFACE",
    )
    widget.resize(1100, 700)
    widget.show()
    for _ in range(3):
        qapp.processEvents()
    yield widget
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


def _letter_editors(composer: Any) -> list[Any]:
    from PySide6.QtWidgets import QTextEdit

    return list(composer._letter_card.findChildren(QTextEdit))


def _the_editor(composer: Any) -> Any:
    editors = _letter_editors(composer)
    assert len(editors) == 1, f"expected one letter editor, found {len(editors)}"
    return editors[0]


def _replace_in_document(editor: Any, old: str, new: str) -> None:
    """Type over ``old`` in the document the way a curator edit would."""
    from PySide6.QtGui import QTextCursor

    plain = editor.toPlainText()
    start = plain.index(old)
    cursor = QTextCursor(editor.document())
    cursor.setPosition(start)
    cursor.setPosition(start + len(old), QTextCursor.MoveMode.KeepAnchor)
    cursor.insertText(new)
    editor.setTextCursor(cursor)


def test_one_editor_holds_header_sections_and_footer(composer: Any) -> None:
    editor = _the_editor(composer)
    plain = editor.toPlainText()
    assert plain.startswith("Hello,")
    assert "Required · metadata · Title" in plain
    assert "A title is required." in plain
    assert "Error · file check · a.csv" in plain
    assert "a.csv is not a CSV table." in plain
    assert plain.rstrip().endswith("Thank you.")
    # No per-section text widgets survive anywhere under the letter card.
    rows = [
        w
        for w in composer._letter_card.findChildren(type(composer._letter_card))
        if w.objectName() == "ResponseLetterRow"
    ]
    assert rows == []
    # Ranges keyed by section id (+ header/footer), ordered, non-overlapping.
    ranges = editor.section_ranges()
    assert {"title", "description", "format"} <= set(ranges)
    ordered = sorted(ranges.values())
    for (s1, e1), (s2, _e2) in itertools.pairwise(ordered):
        assert s1 <= e1 <= s2
    for start, end in ordered:
        assert 0 <= start <= end <= len(plain)


def test_selection_spans_a_section_boundary_as_one_range(composer: Any, qapp: Any) -> None:
    editor = _the_editor(composer)
    from PySide6.QtGui import QTextCursor

    plain = editor.toPlainText()
    title_range = editor.section_ranges()["title"]
    desc_range = editor.section_ranges()["description"]
    start = plain.index("A title is required.")
    end = plain.index("A description is recommended.") + len("A description is recommended.")
    assert title_range[0] <= start <= title_range[1] < desc_range[0] <= end
    cursor = QTextCursor(editor.document())
    cursor.setPosition(start)
    cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qapp.processEvents()
    selected = editor.textCursor().selectedText().replace("\u2029", "\n")
    assert selected == plain[start:end]
    assert "A title is required." in selected
    assert "Recommended · metadata · Description" in selected
    assert "A description is recommended." in selected


def test_single_grey_outline_on_the_one_surface(composer: Any) -> None:
    editor = _the_editor(composer)
    from ui.theme import role

    border = f"border: 1px solid {role('BORDER_CONTROL')}"
    assert border in editor.styleSheet()
    # Nothing else under the letter card carries that outline.
    carriers = [
        w
        for w in composer._letter_card.findChildren(type(composer._letter_card))
        if border in w.styleSheet()
    ]
    assert carriers == [editor]


def test_edit_then_refresh_reapplies_to_that_section_only(composer: Any, qapp: Any) -> None:
    editor = _the_editor(composer)
    _replace_in_document(editor, "A title is required.", "Curator title edit.")
    for _ in range(2):
        qapp.processEvents()
    assert composer.sections()[0]["message"] == "Curator title edit."
    saved = composer.saved_state()

    fresh = [
        _section("title", level="required", message="Fresh title default."),
        _section(
            "description",
            level="recommended",
            field="Description",
            message="A description is recommended.",
        ),
    ]
    composer.set_data(
        fresh,
        ruleset=dict(_RULESET),
        title="A dataset",
        persistent_id="doi:10.5072/FK2/SURFACE",
    )
    assert composer.apply_saved_state(saved) is True
    by_id = {str(s.get("id") or ""): s for s in composer.sections()}
    assert by_id["title"]["message"] == "Curator title edit."
    assert by_id["description"]["message"] == "A description is recommended."
    assert "Curator title edit." in _the_editor(composer).toPlainText()


def test_exported_text_equals_the_pre_change_assembly(composer: Any, qapp: Any) -> None:
    editor = _the_editor(composer)
    _replace_in_document(editor, "A title is required.", "Curator title edit.")
    _replace_in_document(editor, "Hello,", "Dear depositor,")
    for _ in range(2):
        qapp.processEvents()
    expected = (
        "Dear depositor,\n"
        "\n"
        "1. **Required:** metadata · Title — Curator title edit.\n"
        "2. **Recommended:** metadata · Description — A description is recommended.\n"
        "3. **Error:** file check · a.csv — a.csv is not a CSV table.\n"
        "\n"
        "Thank you.\n"
    )
    assert composer.text() == expected


def test_link_highlights_toggle_still_works_over_the_unified_document(
    composer: Any, qapp: Any
) -> None:
    editor = _the_editor(composer)
    from PySide6.QtGui import QTextCursor

    def _alpha(sid: str) -> float:
        start = editor.section_start(sid)
        block = editor.document().findBlock(start)
        return float(block.blockFormat().background().color().alphaF())

    composer._on_card_activated("title")
    qapp.processEvents()
    assert composer._active == "title"
    assert editor.active_section() == "title"
    assert composer._arrows._active == "title"
    assert _alpha("title") == pytest.approx(0.72, abs=0.02)
    assert _alpha("description") == pytest.approx(0.32, abs=0.02)

    # Moving the caret into another section moves the highlight with it.
    cursor = QTextCursor(editor.document())
    cursor.setPosition(editor.section_start("description") + 2)
    editor.setTextCursor(cursor)
    composer._on_letter_cursor_moved()
    qapp.processEvents()
    assert composer._active == "description"
    assert _alpha("description") == pytest.approx(0.72, abs=0.02)

    composer.set_highlights(False)
    for _ in range(2):
        qapp.processEvents()
    assert composer._active is None
    assert editor.active_section() is None
    assert not composer._arrows.isVisible()
    assert _alpha("description") == pytest.approx(0.32, abs=0.02)

    composer.set_highlights(True)
    for _ in range(2):
        qapp.processEvents()
    assert composer._arrows.isVisibleTo(composer)
