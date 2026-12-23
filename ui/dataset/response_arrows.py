"""Connector lines between recommendation cards and the letter surface.

Mouse-transparent overlay above the composer: one line per linked finding,
from its card (right column) to its section's lead line in the single letter
document (left column). Extracted from ``response_composer.py`` when the
letter became one surface (dv-jc5i) so the composer stays under its cap.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPen, QPolygonF, QTextCursor
from PySide6.QtWidgets import QWidget

from ui.theme import role

if TYPE_CHECKING:  # pragma: no cover - typing only
    from ui.dataset.response_letter import LetterEditor

#: Connector colour per severity (the arrow follows the finding).
ARROW_ROLE: dict[str, str] = {
    "error": "TEXT_DANGER",
    "warning": "TEXT_WARNING",
    "required": "ACCENT_PRIMARY",
    "recommended": "ACCENT_TERTIARY",
}


class ArrowOverlay(QWidget):
    """Mouse-transparent layer drawing one line per linked finding."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ResponseArrowOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._links: list[tuple[QWidget, str, str]] = []
        self._editor: LetterEditor | None = None
        self._active: str | None = None
        self._enabled = True
        self.hide()

    def set_links(
        self,
        links: Sequence[tuple[QWidget, str, str]],
        editor: LetterEditor | None = None,
    ) -> None:
        self._links = list(links)
        if editor is not None:
            self._editor = editor
        self.sync()

    def set_active(self, section_id: str | None) -> None:
        if section_id == self._active:
            return
        self._active = section_id
        self.update()

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = enabled
        self.sync()

    def sync(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.setGeometry(parent.rect())
        self.raise_()
        self.update()
        self.setVisible(self._enabled and bool(self._links))

    def paintEvent(self, _event: QPaintEvent) -> None:
        parent = self.parentWidget()
        if parent is None or not self._links:
            return
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            for card, section_id, category in self._links:
                if not card.isVisible():
                    continue
                self._draw_one(painter, card, section_id, category)
        finally:
            painter.end()

    def event(self, event: QEvent) -> bool:
        # The line colour is read from the role table at paint time, so a
        # live theme switch (a new palette) must repaint it.
        if event.type() == QEvent.Type.PaletteChange:
            self.update()
        return super().event(event)

    def _draw_one(self, painter: QPainter, card: QWidget, section_id: str, category: str) -> None:
        parent = self.parentWidget()
        editor = self._editor
        if parent is None or editor is None or not editor.isVisible():
            return
        start = editor.section_start(section_id)
        if start is None:
            return
        cursor = QTextCursor(editor.document())
        cursor.setPosition(start)
        rect = editor.cursorRect(cursor)
        viewport = editor.viewport()
        target = viewport.mapTo(parent, QPoint(viewport.width(), rect.y() + rect.height() // 2))
        card_point = card.mapTo(parent, QPoint(0, card.height() // 2))
        x1 = float(card_point.x()) - 1.0
        y1 = float(card_point.y())
        x2 = float(target.x()) + 2.0
        y2 = float(target.y())
        if x1 <= x2 + 24.0:
            return
        is_active = self._active is not None and self._active == section_id
        dimmed = self._active is not None and not is_active
        color = QColor(role(ARROW_ROLE.get(category, "ACCENT_PRIMARY")))
        # A hairline: the connector points at a paragraph, it is not a bar.
        pen = QPen(color)
        pen.setWidthF(2.6 if is_active else 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setOpacity(0.3 if dimmed else 1.0)
        painter.setPen(pen)
        head_len = 9.0
        head_half = 4.5
        neck_x = x2 + head_len
        dx = max(6.0, (x1 - neck_x) * 0.5)
        path = QPainterPath(QPointF(x1, y1))
        path.cubicTo(QPointF(x1 - dx, y1), QPointF(neck_x + dx, y2), QPointF(neck_x, y2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(
            QPolygonF(
                [
                    QPointF(neck_x, y2 - head_half),
                    QPointF(x2, y2),
                    QPointF(neck_x, y2 + head_half),
                ]
            )
        )
        painter.setOpacity(1.0)
