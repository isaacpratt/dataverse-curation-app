"""Scroll anchoring for the Response composer (dv-a2os).

When the findings sidebar collapses or expands, the letter rewraps and
changes height over several frames. These helpers capture the content
at the viewport top before the toggle and put it back at the same
screen offset after the reflow, wherever that top falls: inside the
letter (a document character position), below the editor (a point in
the widget straddling the top), above the editor (the bar value
itself), or pinned at the bottom.

Extracted from ``response_composer.py`` when the anchor grew that
module past its size cap; the composer keeps thin wrappers with the
same names.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QScrollArea, QTextEdit, QWidget

#: An anchor is ``(bar, payload, y)``: ``y`` is the anchored point's
#: viewport y at capture; ``payload`` picks the point back out —
#: ``int`` document character position, ``(widget, inner_y)`` pair,
#: ``"bottom"`` for pinned-at-maximum, ``None`` for keep-the-bar-value.
Anchor = tuple[Any, Any, int]


def doc_pos_y(editor: QTextEdit, position: int, viewport: QWidget) -> int | None:
    """Return the viewport y of a document character position's line top."""
    if not editor.isVisible() or not viewport.isAncestorOf(editor):
        return None
    document = editor.document()
    cursor = QTextCursor(document)
    cursor.setPosition(max(0, min(position, document.characterCount() - 1)))
    rect = editor.cursorRect(cursor)
    return int(editor.viewport().mapTo(viewport, QPoint(0, rect.y())).y())


def anchor_point_y(editor: QTextEdit, anchor: Anchor, viewport: QWidget) -> int | None:
    """Return the anchored point's current viewport y (None when not measurable)."""
    payload = anchor[1]
    if payload is None or isinstance(payload, str):
        return None
    if isinstance(payload, int):
        return doc_pos_y(editor, payload, viewport)
    widget, inner_y = payload
    return int(widget.mapTo(viewport, QPoint(0, int(inner_y))).y())


def capture_anchor(
    editor: QTextEdit, sidebar_card: QWidget, area: QScrollArea | None
) -> Anchor | None:
    """Capture the anchor for the content at ``area``'s viewport top.

    The previous anchor named the section whose lead line straddled the
    top. That left dead zones with no anchor at all — the header above
    the first section, the margin gap at every section boundary, the
    footer, and everything above or below the editor — and in those
    zones the toggle simply kept the numeric bar value while the
    rewrap above the top shrank, dropping the view by exactly that
    shrink (measured −32 px in the header zone and −128 px at a
    mid-letter gap, dv-a2os). Where a lead anchor did exist it pinned
    the lead, not the line at the top, so a top deep in a section still
    drifted by the rewrap between them.
    """
    if area is None:
        return None
    viewport = area.viewport()
    bar = area.verticalScrollBar()
    if bar.maximum() > 0 and bar.value() >= bar.maximum():
        # Pinned to the bottom: stay pinned to the new maximum. The
        # content below the top shrinks past the point where the
        # captured offset is reachable, so preservation would clamp
        # there anyway; pinning makes the round-trip symmetric.
        return (bar, "bottom", 0)
    if editor.isVisible() and viewport.isAncestorOf(editor):
        inner = editor.viewport()
        origin_y = inner.mapTo(viewport, QPoint(0, 0)).y()
        if origin_y <= 0 < origin_y + inner.height() and inner.width() > 0:
            x = max(0, min(inner.width() - 1, inner.width() // 2))
            point = inner.mapFrom(viewport, QPoint(x, 0))
            cursor = editor.cursorForPosition(point)
            y = doc_pos_y(editor, cursor.position(), viewport)
            if y is not None:
                return (bar, cursor.position(), y)
        if origin_y > 0:
            # The top is above the editor (page margin, letter-card
            # header): nothing above it changes height on a toggle,
            # so the bar value itself is the anchor.
            return (bar, None, bar.value())
    # The top is at or below the editor.
    return _widget_anchor_below_editor(sidebar_card, area, viewport, bar)


def _widget_anchor_below_editor(
    sidebar_card: QWidget, area: QScrollArea, viewport: QWidget, bar: Any
) -> Anchor:
    """Anchor on the smallest visible widget straddling the top.

    The sidebar subtree is excluded (it is the thing being hidden).
    The letter card and the cards below the composer qualify; their
    tops do not move relative to the content above the editor.
    """
    content = area.widget()
    if content is not None:
        best: tuple[int, QWidget, int, int] | None = None
        for widget in content.findChildren(QWidget):
            if widget is sidebar_card or sidebar_card.isAncestorOf(widget):
                continue
            if widget.height() <= 0 or not widget.isVisible():
                continue
            top = widget.mapTo(viewport, QPoint(0, 0)).y()
            if top <= 0 < top + widget.height():
                candidate = (widget.height(), widget, -top, top)
                if best is None or candidate[0] < best[0]:
                    best = candidate
        if best is not None:
            return (bar, (best[1], best[2]), best[3])
    return (bar, None, bar.value())


def restore_anchor(editor: QTextEdit, anchor: Anchor, area: QScrollArea | None) -> None:
    """Put the anchored point back at its captured viewport offset.

    Restoring the captured offset (not snapping to y=0) is what keeps
    a natural mid-line scroll natural (dv-qcjj). Near the bottom the
    required value can exceed the shrunken maximum; Qt clamps the
    bar there, which is the bottom-pinned behaviour (dv-a2os).
    """
    bar, payload, offset = anchor
    try:
        viewport = area.viewport() if area is not None else None
        if viewport is None:
            return
        if payload is None:
            bar.setValue(offset)
            return
        if isinstance(payload, str):
            bar.setValue(bar.maximum())
            return
        y = anchor_point_y(editor, anchor, viewport)
        if y is None:
            return
        delta = y - offset
        if delta:
            bar.setValue(max(0, bar.value() + delta))
    except Exception:
        pass


def layout_signature(
    editor: QTextEdit, anchor: Anchor, area: QScrollArea | None
) -> tuple[int, ...]:
    """Scroll-independent layout fingerprint for the settle loop.

    A point's viewport y shifts with the bar, so the comparable
    position is ``y_viewport + bar value`` (content coordinates).
    The signature covers everything the reflow changes last: the
    bar range (a shrink can clamp the bar after a restore, dv-qcjj),
    the editor size and document height, and the anchored point
    itself in content coordinates — including the transient frames
    where widget geometry and document layout disagree.
    """
    if area is None:
        return ()
    viewport = area.viewport()
    bar = area.verticalScrollBar()
    editor_top = -1
    if editor.isVisible() and viewport.isAncestorOf(editor):
        editor_top = editor.viewport().mapTo(viewport, QPoint(0, 0)).y() + bar.value()
    point = anchor_point_y(editor, anchor, viewport)
    point_content_y = point + bar.value() if point is not None else -1
    doc_height = -1
    try:
        doc_height = round(editor.document().documentLayout().documentSize().height())
    except Exception:
        pass
    return (
        bar.maximum(),
        bar.pageStep(),
        editor.width(),
        editor.height(),
        doc_height,
        point_content_y,
        editor_top,
    )


__all__ = [
    "Anchor",
    "anchor_point_y",
    "capture_anchor",
    "doc_pos_y",
    "layout_signature",
    "restore_anchor",
]
