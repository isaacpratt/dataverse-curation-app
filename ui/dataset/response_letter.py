"""The Draft response letter as one text surface (dv-jc5i).

One ``QTextDocument`` holds the whole letter: the header block(s), then per
included section its lead line (severity/kind/field chips as formatted runs)
and paragraph, then the footer block(s). Section boundaries are character
ranges keyed by section id, adjusted on every document change, so per-section
edits still map back to their section (refresh reapplication, working-copy
persistence, export) while selection, cursor and undo span the whole text.

The light-grey ``BORDER_SUBTLE`` outline (the ``response_text`` sheet) sits on
this single surface only; inside it, sections carry the light category wash the
per-section rows used to paint, raised for the linked/active section. The wash
is a block format, so the paragraph text must carry no character background of
its own: an opaque char background paints over the block wash wherever a glyph
sits, leaving the wash visible only outside the text fragments (dv-yptv).
"""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QMouseEvent,
    QResizeEvent,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import QWidget

from ui.dataset.response_findings import (
    _ROW_ACTIVE,
    _ROW_IDLE,
    AutoText,
    section_category,
    section_lead,
    section_text,
)
from ui.theme import role
from ui.widgets import set_sheet

HEADER_KEY = "__header__"
FOOTER_KEY = "__footer__"
_LEAD_SEP = " · "
_SECTION_MARGIN = 6


def _adjust_start(pos: int, start: int, removed: int, added: int) -> int:
    """Return the new position of a range-start anchor after a document change."""
    end_old = start + removed
    if pos < start:
        return pos
    if pos > end_old:
        return pos + added - removed
    if removed == 0:
        return start  # insertion at the range start is inside the range
    if pos == start:
        return start  # a replacement at the range start belongs to the range
    return start + added  # the start was swallowed by the edit


def _adjust_end(pos: int, start: int, removed: int, added: int) -> int:
    """Return the new position of a range-end anchor after a document change."""
    end_old = start + removed
    if pos < start:
        return pos
    if pos > end_old:
        return pos + added - removed
    if removed == 0:
        return start + added  # insertion at the range end is inside the range
    if pos == start:
        return start  # the edit begins where the range ends: outside it
    return start + added  # swallowed by, or ending at, the edit: include it


def _lines(text: str) -> list[str]:
    return [line[:-1] if line.endswith("\r") else line for line in str(text or "").split("\n")]


def _chip_format(background: str, foreground: str) -> QTextCharFormat:
    fmt = QTextCharFormat()
    fmt.setBackground(QColor(role(background)))
    fmt.setForeground(QColor(role(foreground)))
    fmt.setFontWeight(QFont.Weight.DemiBold)
    return fmt


class LetterEditor(AutoText):
    """The single editable surface for the whole response letter.

    Signals:
    - ``edited``: the document changed through a curator edit (not a rebuild).
    - ``hoveredSection``: section id under the pointer, or ``None``.
    - ``focused`` / ``heightChanged``: inherited from ``AutoText``.
    """

    edited = Signal()
    hoveredSection = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("", parent=parent)
        self.setObjectName("ResponseLetterEditor")
        self._ranges: dict[str, tuple[int, int]] = {}
        self._range_order: list[str] = []
        self._leads: dict[str, list[tuple[str, str, str]]] = {}
        self._lead_plains: dict[str, str] = {}
        self._categories: dict[str, str] = {}
        self._active_section: str | None = None
        self._building = False
        self._sync_pending = False
        self._hover_section: str | None = None
        # Rebuilds the inline chip formats (and section washes) on a theme
        # switch; the sheet itself paints nothing extra.
        set_sheet(self, "response_lead")
        self.textChanged.connect(self._on_text_changed)
        document = self.document()
        document.contentsChange.connect(self._on_contents_change)

    # -- building ------------------------------------------------------------
    def _insert_lead_run(self, cursor: QTextCursor, sid: str) -> None:
        for index, (label, bg, fg) in enumerate(self._leads.get(sid, [])):
            if index:
                cursor.insertText(_LEAD_SEP, QTextCharFormat())
            cursor.insertText(label, _chip_format(bg, fg))

    def _insert_text_lines(self, cursor: QTextCursor, text: str) -> None:
        # Plain lines take the default character format (no foreground or
        # background of their own): the cursor otherwise carries the last
        # lead chip's opaque background into the paragraph, covering the
        # block wash behind every glyph (dv-yptv).
        for index, line in enumerate(_lines(text)):
            if index:
                cursor.insertBlock()
            if line:
                cursor.insertText(line, QTextCharFormat())

    def _document_plan(
        self, sections: list[dict[str, Any]], header: str, footer: str
    ) -> list[tuple[str, tuple[str, str]]]:
        """(range key, (kind, payload)) blocks in document order."""
        plan: list[tuple[str, tuple[str, str]]] = [(HEADER_KEY, ("lines", header))]
        for section in sections:
            if not section.get("included"):
                continue
            sid = str(section.get("id") or "")
            plan.append((sid, ("lead", sid)))
            plan.append((sid, ("lines", section_text(section))))
        plan.append((FOOTER_KEY, ("lines", footer)))
        return plan

    def _fill_document(
        self, cursor: QTextCursor, plan: list[tuple[str, tuple[str, str]]]
    ) -> tuple[dict[str, tuple[int, int]], list[str]]:
        ranges: dict[str, tuple[int, int]] = {}
        order: list[str] = []

        def _record(key: str) -> None:
            if key not in ranges:
                ranges[key] = (cursor.position(), cursor.position())
                order.append(key)

        def _finish(key: str) -> None:
            ranges[key] = (ranges[key][0], cursor.position())

        first = True
        for key, (kind, payload) in plan:
            blocks: list[tuple[str, str]] = (
                [("lead", payload)]
                if kind == "lead"
                else [("lines", line) for line in _lines(payload)]
            )
            for block_kind, block_payload in blocks:
                if not first:
                    cursor.insertBlock()
                first = False
                _record(key)
                if block_kind == "lead":
                    self._insert_lead_run(cursor, block_payload)
                elif block_payload:
                    # Default char format, for the same reason as
                    # ``_insert_text_lines``: never the lead chip's colours.
                    cursor.insertText(block_payload, QTextCharFormat())
                _finish(key)
        return ranges, order

    def set_letter(
        self,
        sections: list[dict[str, Any]],
        *,
        header: str = "",
        footer: str = "",
        active: str | None = None,
    ) -> None:
        """Rebuild the whole document from the section dicts."""
        self._leads = {}
        self._lead_plains = {}
        self._categories = {}
        for section in sections:
            sid = str(section.get("id") or "")
            self._leads[sid] = section_lead(section)
            self._lead_plains[sid] = " · ".join(label for label, _b, _f in self._leads[sid])
            self._categories[sid] = section_category(section)

        self._building = True
        try:
            document = self.document()
            document.clear()
            cursor = QTextCursor(document)
            ranges, order = self._fill_document(
                cursor, self._document_plan(sections, header, footer)
            )
            cursor.setPosition(0)
            self.setTextCursor(cursor)
            self._ranges = ranges
            self._range_order = order
        finally:
            self._building = False
            self._sync_pending = False
        self.document().clearUndoRedoStacks()
        self._active_section = active
        self._apply_tints()
        self._fit_height()

    def replace_range(self, key: str, text: str) -> bool:
        """Replace one range's content in place (lead restored for sections)."""
        current = self._ranges.get(key)
        if current is None:
            return False
        start, old_end = current
        self._building = True
        try:
            document = self.document()
            cursor = QTextCursor(document)
            cursor.setPosition(start)
            cursor.setPosition(old_end, QTextCursor.MoveMode.KeepAnchor)
            cursor.beginEditBlock()
            cursor.removeSelectedText()
            if key in self._leads:
                self._insert_lead_run(cursor, key)
                cursor.insertBlock()
            self._insert_text_lines(cursor, text)
            new_end = cursor.position()
            cursor.endEditBlock()
        finally:
            self._building = False
        delta = new_end - old_end
        shifted: dict[str, tuple[int, int]] = {}
        for other, (s, e) in self._ranges.items():
            if other == key:
                shifted[other] = (start, new_end)
            elif s >= old_end:
                shifted[other] = (s + delta, e + delta)
            else:
                shifted[other] = (s, e)
        self._ranges = shifted
        self._apply_tints()
        self._fit_height()
        if self._sync_pending:
            self._sync_pending = False
            self.edited.emit()
        return True

    # -- extraction ------------------------------------------------------------
    def _slice(self, key: str) -> str:
        bounds = self._ranges.get(key)
        if bounds is None:
            return ""
        start, end = bounds
        return self.document().toPlainText()[start:end]

    def section_message(self, section_id: str) -> str:
        """Paragraph for one section (lead line stripped while it is intact)."""
        text = self._slice(section_id)
        first, _sep, rest = text.partition("\n")
        if first.strip() == self._lead_plains.get(section_id, ""):
            return rest
        return text

    def extract(self) -> tuple[str, str, dict[str, str]]:
        """(header, footer, {section id: message}) read back from the ranges."""
        messages = {
            key: self.section_message(key)
            for key in self._range_order
            if key not in (HEADER_KEY, FOOTER_KEY)
        }
        return self._slice(HEADER_KEY), self._slice(FOOTER_KEY), messages

    # -- ranges ------------------------------------------------------------------
    def section_ranges(self) -> dict[str, tuple[int, int]]:
        return dict(self._ranges)

    def range_for(self, key: str) -> tuple[int, int] | None:
        return self._ranges.get(key)

    def section_start(self, section_id: str) -> int | None:
        bounds = self._ranges.get(section_id)
        return bounds[0] if bounds is not None else None

    def section_end(self, section_id: str) -> int | None:
        bounds = self._ranges.get(section_id)
        return bounds[1] if bounds is not None else None

    def section_at_position(self, position: int) -> str | None:
        for key in self._range_order:
            if key in (HEADER_KEY, FOOTER_KEY):
                continue
            start, end = self._ranges[key]
            if start <= position <= end:
                return key
        return None

    def section_at_cursor(self) -> str | None:
        return self.section_at_position(self.textCursor().position())

    def active_section(self) -> str | None:
        return self._active_section

    def set_active_section(self, section_id: str | None) -> None:
        if section_id == self._active_section:
            return
        self._active_section = section_id
        self._apply_tints()

    # -- document change tracking ---------------------------------------------------
    def _on_text_changed(self) -> None:
        if self._building:
            self._sync_pending = True
            return
        self.edited.emit()

    def _on_contents_change(self, from_pos: int, chars_removed: int, chars_added: int) -> None:
        if self._building:
            return
        adjusted: dict[str, tuple[int, int]] = {}
        for key, (start, end) in self._ranges.items():
            new_start = _adjust_start(start, from_pos, chars_removed, chars_added)
            new_end = _adjust_end(end, from_pos, chars_removed, chars_added)
            adjusted[key] = (new_start, max(new_start, new_end))
        self._ranges = adjusted

    # -- tint + lead formats ---------------------------------------------------------
    def _blocks_for(self, key: str) -> list[Any]:
        bounds = self._ranges.get(key)
        if bounds is None:
            return []
        start, end = bounds
        document = self.document()
        first = document.findBlock(start)
        if not first.isValid():
            return []
        last = document.findBlock(max(start, end - 1)) if end > start else first
        blocks: list[Any] = []
        block = first
        while block.isValid():
            blocks.append(block)
            if block == last:
                break
            block = block.next()
        return blocks

    def _apply_tints(self) -> None:
        # Block-format writes emit contentsChange(pos, len, len) pseudo-edits;
        # the text did not change, so ranges must not move while painting.
        was_building = self._building
        self._building = True
        try:
            self._paint_tints()
        finally:
            self._building = was_building

    def _paint_tints(self) -> None:
        """Category wash per section (raised for the active one), margins."""
        for key in self._range_order:
            blocks = self._blocks_for(key)
            if not blocks:
                continue
            is_section = key not in (HEADER_KEY, FOOTER_KEY)
            for index, block in enumerate(blocks):
                fmt = QTextBlockFormat(block.blockFormat())
                if is_section:
                    category = self._categories.get(key, "recommended")
                    raised = self._active_section == key
                    colour_role = (_ROW_ACTIVE if raised else _ROW_IDLE).get(
                        category, "ACCENT_TINT"
                    )
                    colour = QColor(role(colour_role))
                    colour.setAlphaF(0.72 if raised else 0.32)
                    fmt.setBackground(QBrush(colour))
                    if index == 0:
                        fmt.setTopMargin(_SECTION_MARGIN)
                    if index == len(blocks) - 1:
                        fmt.setBottomMargin(_SECTION_MARGIN)
                else:
                    fmt.setBackground(QBrush())
                QTextCursor(block).setBlockFormat(fmt)
                if not (is_section and index == 0):
                    # The lead line's chips keep their own opaque faces; every
                    # other block's text must let the block wash paint behind
                    # its glyphs. Clearing the character background here keeps
                    # that true however the text got its format (a paste, a
                    # drag, typing at the lead boundary), and the block format
                    # itself tracks the ranges as the text shifts (dv-yptv).
                    self._clear_char_background(block)

    def _clear_char_background(self, block: Any) -> None:
        fmt = QTextCharFormat()
        fmt.setBackground(QBrush())
        document = self.document()
        cursor = QTextCursor(document)
        cursor.setPosition(block.position())
        cursor.setPosition(block.position() + len(block.text()), QTextCursor.MoveMode.KeepAnchor)
        cursor.setCharFormat(fmt)

    def _apply_lead_formats(self) -> None:
        """Rebuild the inline chip colours for the active theme (retheme hook)."""
        was_building = self._building
        self._building = True
        try:
            self._paint_lead_formats()
        finally:
            self._building = was_building

    def _paint_lead_formats(self) -> None:
        document = self.document()
        for sid, spec in self._leads.items():
            bounds = self._ranges.get(sid)
            if bounds is None or not spec:
                continue
            first_line = self._slice(sid).partition("\n")[0]
            if first_line.strip() != self._lead_plains.get(sid, ""):
                # The curator edited (or removed) the lead line; leave their
                # text exactly as typed, as the per-row editor used to.
                continue
            block = document.findBlock(bounds[0])
            if not block.isValid():
                continue
            leading = len(first_line) - len(first_line.lstrip())
            pos = block.position() + leading
            for index, (label, bg, fg) in enumerate(spec):
                if index:
                    pos += len(_LEAD_SEP)
                cursor = QTextCursor(document)
                cursor.setPosition(pos)
                cursor.setPosition(pos + len(label), QTextCursor.MoveMode.KeepAnchor)
                cursor.setCharFormat(_chip_format(bg, fg))
                pos += len(label)
        self._apply_tints()
        self._fit_height()

    # -- height fit ---------------------------------------------------------------------
    def _fit_height(self) -> None:
        if getattr(self, "_fitting", False):
            return
        try:
            self._fitting = True
            width = max(1, self.viewport().width())
            if width <= 1:
                return
            layout = self.document().documentLayout()
            height = layout.documentSize().height()
            chrome = max(0, self.height() - self.viewport().height())
            fitted = max(self._min_height, math.ceil(height) + chrome + 1)
            if fitted != self.height():
                self.setFixedHeight(fitted)
                self.heightChanged.emit()
        except Exception:
            pass
        finally:
            self._fitting = False

    # -- pointer --------------------------------------------------------------------------
    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        super().mouseMoveEvent(event)
        try:
            position = self.cursorForPosition(event.position().toPoint()).position()
            section_id = self.section_at_position(position)
        except Exception:
            section_id = None
        if section_id != self._hover_section:
            self._hover_section = section_id
            self.hoveredSection.emit(section_id)

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        if self._hover_section is not None:
            self._hover_section = None
            self.hoveredSection.emit(None)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_height()


__all__ = ["FOOTER_KEY", "HEADER_KEY", "LetterEditor"]
