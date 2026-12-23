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


def test_single_light_grey_outline_on_the_one_surface(composer: Any, qapp: Any) -> None:
    editor = _the_editor(composer)
    from ui.theme import role

    border = f"border: 1px solid {role('BORDER_SUBTLE')}"
    assert border in editor.styleSheet()
    # Nothing else under the letter card carries that outline.
    carriers = [
        w
        for w in composer._letter_card.findChildren(type(composer._letter_card))
        if border in w.styleSheet()
    ]
    assert carriers == [editor]
    # Painted pixels: the top edge is the light-grey subtle border in light,
    # and the soft dark-theme subtle border in dark (dv-yptv).
    light_edge = role("BORDER_SUBTLE", "light").lower()
    img = editor.grab().toImage()
    assert img.pixelColor(editor.width() // 2, 0).name().lower() == light_edge
    from ui import theme

    try:
        theme.set_active_theme("dark")
        theme.apply_theme(qapp, "dark", retheme=True)
        for _ in range(3):
            qapp.processEvents()
        dark_edge = role("BORDER_SUBTLE", "dark").lower()
        img = editor.grab().toImage()
        assert img.pixelColor(editor.width() // 2, 0).name().lower() == dark_edge
        assert f"border: 1px solid {role('BORDER_SUBTLE', 'dark')}" in editor.styleSheet()
    finally:
        theme.set_active_theme("light")
        theme.apply_theme(qapp, "light", retheme=True)
        for _ in range(3):
            qapp.processEvents()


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


def _cell_background(editor: Any, image: Any, pos: int) -> str:
    """Majority colour in one character cell (the paint behind the glyph)."""
    from collections import Counter

    from PySide6.QtGui import QTextCursor

    document = editor.document()
    cursor = QTextCursor(document)
    cursor.setPosition(pos)
    rect = editor.cursorRect(cursor)
    nxt = QTextCursor(document)
    nxt.setPosition(pos + 1)
    x0, x1 = rect.x(), editor.cursorRect(nxt).x()
    if x1 <= x0:
        x1 = x0 + max(1, rect.width())
    counts: Counter[str] = Counter()
    for y in range(rect.y(), rect.y() + rect.height()):
        for x in range(x0, x1):
            if 0 <= x < image.width() and 0 <= y < image.height():
                counts[image.pixelColor(x, y).name().lower()] += 1
    assert counts, f"no pixels sampled for position {pos}"
    return str(counts.most_common(1)[0][0])


def _line_background(editor: Any, image: Any, pos: int) -> str:
    """Colour at the trailing end of pos's line (the block wash, no text)."""
    from PySide6.QtGui import QTextCursor

    cursor = QTextCursor(editor.document())
    cursor.setPosition(pos)
    rect = editor.cursorRect(cursor)
    y = rect.y() + rect.height() // 2
    x = image.width() - 3
    return str(image.pixelColor(x, y).name()).lower()


def test_hover_wash_paints_behind_glyphs_and_spaces(composer: Any, qapp: Any) -> None:
    """Hover wash must paint behind glyphs, not only in the gaps (dv-yptv).

    The paragraph fragments used to inherit the last lead chip's opaque
    character background, which covered the block-format section wash
    everywhere a glyph sat; the wash showed only outside the text
    fragments. Sampled majority pixels in a glyph cell, a space cell and
    the trailing line band must therefore all be the same wash colour.
    """
    editor = _the_editor(composer)
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent, QTextCursor

    plain = editor.toPlainText()
    para = plain.index("A title is required.")
    glyph_pos = para + 2  # the "t" of "title"
    space_pos = para + 1  # the space after "A"

    def _samples(glyph: int, space: int) -> tuple[str, str, str]:
        for _ in range(3):
            qapp.processEvents()
        img = editor.viewport().grab().toImage()
        return (
            _cell_background(editor, img, glyph),
            _cell_background(editor, img, space),
            _line_background(editor, img, glyph),
        )

    idle_glyph, idle_space, idle_trail = _samples(glyph_pos, space_pos)
    assert idle_glyph == idle_space == idle_trail

    # Hover the section through the editor's own mouse path.
    cursor = QTextCursor(editor.document())
    cursor.setPosition(glyph_pos)
    rect = editor.cursorRect(cursor)
    point = QPointF(rect.x() + 1, rect.y() + rect.height() / 2)
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        point,
        point,
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    editor.mouseMoveEvent(event)
    for _ in range(3):
        qapp.processEvents()
    assert editor.active_section() == "title"
    assert composer._active == "title"

    hover_glyph, hover_space, hover_trail = _samples(glyph_pos, space_pos)
    assert hover_glyph == hover_space == hover_trail
    assert hover_glyph != idle_glyph  # raised from the idle wash

    # The neighbouring section keeps its idle wash behind its glyphs.
    desc_para = plain.index("A description is recommended.")
    for _ in range(3):
        qapp.processEvents()
    desc_img = editor.viewport().grab().toImage()
    desc_glyph = _cell_background(editor, desc_img, desc_para + 2)
    desc_trail = _line_background(editor, desc_img, desc_para + 2)
    assert desc_glyph == desc_trail
    assert desc_glyph != hover_glyph

    # Typing in the hovered section shifts the ranges; the wash still
    # paints behind the (shifted) glyphs and spaces.
    insert_at = plain.index("is required")
    typer = QTextCursor(editor.document())
    typer.setPosition(insert_at)
    typer.insertText("really ")
    for _ in range(3):
        qapp.processEvents()
    shifted = editor.toPlainText()
    para2 = shifted.index("A title really is required.")
    glyph2, space2, trail2 = _samples(para2 + 2, para2 + 1)
    assert glyph2 == space2 == trail2 == hover_glyph
