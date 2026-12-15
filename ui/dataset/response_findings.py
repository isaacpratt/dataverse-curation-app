"""The Response composer's building blocks: finding cards and shared helpers.

The letter itself is ONE text surface (``ui/dataset/response_letter.py``):
one document holding the header, every included section's lead line and
paragraph, and the footer, with section ranges keyed by id - so a
drag-selection runs continuously across section boundaries (dv-jc5i). The
per-section row widgets this module used to build made each paragraph its
own editor, which is exactly what stopped selection at every boundary.

The composer itself (the two columns and the connector lines) lives in
``ui/dataset/response_composer.py``.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFocusEvent, QMouseEvent, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ui.i18n import t
from ui.theme import FONT_BODY, FONT_SMALL, role
from ui.widgets import (
    TimerOwnerMixin,
    ToggleSwitch,
    make_action_button,
    make_badge,
    make_elided_label,
    make_icon_button,
    make_text_label,
    set_sheet,
)

#: Severity categories, in the order the filter chips show them.
CATEGORIES: tuple[str, ...] = ("error", "warning", "required", "recommended")

#: Severity badge face per category (background, text, border role names).
BADGE_ROLES: dict[str, tuple[str, str, str]] = {
    "error": ("BADGE_RED_SOFT_BG", "BADGE_RED_SOFT_TEXT", "BADGE_RED_SOFT_BORDER"),
    "warning": ("BADGE_AMBER_BG", "BADGE_AMBER_TEXT", "BADGE_AMBER_BORDER"),
    "required": ("BADGE_BLUE_BG", "BADGE_BLUE_TEXT", "BADGE_BLUE_BORDER"),
    "recommended": ("BADGE_VIOLET_BG", "BADGE_VIOLET_TEXT", "BADGE_VIOLET_BORDER"),
}

_ROW_IDLE: dict[str, str] = {
    "error": "STATE_ERROR_SURFACE",
    "warning": "STATE_WARNING_SURFACE",
    "required": "ACCENT_TINT",
    "recommended": "BADGE_VIOLET_BG",
}

_ROW_ACTIVE: dict[str, str] = {
    "error": "BADGE_RED_SOFT_BG",
    "warning": "BADGE_AMBER_BG",
    "required": "ACCENT_FOCUS_TINT",
    "recommended": "BADGE_VIOLET_BORDER",
}

_CATEGORY_LABEL_KEY: dict[str, str] = {
    "error": "detail.response.category_error",
    "warning": "detail.response.category_warning",
    "required": "detail.response.category_required",
    "recommended": "detail.response.category_recommended",
}


def section_category(section: dict[str, Any]) -> str:
    """Return the severity bucket one section belongs to (never raises)."""
    level = str(section.get("level") or "").lower()
    if level == "error":
        return "error"
    if level == "warning":
        return "warning"
    if level == "required":
        return "required"
    return "recommended"


def section_text(section: dict[str, Any]) -> str:
    """Return the editable paragraph for one section."""
    return str(section.get("message") or "")


def section_default(section: dict[str, Any]) -> str:
    """Return the paragraph as the template renders it (what Reset restores)."""
    default = section.get("default_message")
    if isinstance(default, str) and default.strip():
        return default
    return str(section.get("template") or "")


def section_lead(section: dict[str, Any]) -> list[tuple[str, str, str]]:
    """Chip runs opening one section in the letter: (label, bg role, fg role).

    The chips are the first line of the section's own text in the unified
    letter document, not widgets beside it: that is what makes them
    selectable with the paragraph and copied with it (dv-u24z).
    """
    category = section_category(section)
    category_bg, category_fg, _border = BADGE_ROLES[category]
    lead: list[tuple[str, str, str]] = [
        (t(_CATEGORY_LABEL_KEY[category]), category_bg, category_fg),
        (
            t("detail.response.kind_metadata")
            if section.get("kind") == "metadata"
            else t("detail.response.kind_file_check"),
            "BADGE_NEUTRAL_BG",
            "BADGE_NEUTRAL_TEXT",
        ),
        (
            str(section.get("field") or section.get("label") or ""),
            "SURFACE_SUBTLE",
            "TEXT_MUTED",
        ),
    ]
    return [item for item in lead if item[0].strip()]


def section_lead_plain(section: dict[str, Any]) -> str:
    """Return the lead line as plain text (what extraction strips from a range)."""
    return " · ".join(label for label, _bg, _fg in section_lead(section))


def section_is_customized(section: dict[str, Any]) -> bool:
    """Return True when the curator changed this paragraph away from its template."""
    default = section_default(section).strip()
    return bool(default) and section_text(section).strip() != default


def category_badge(section: dict[str, Any]) -> Any:
    """Build the severity pill for one section (same face in both columns)."""
    category = section_category(section)
    background, foreground, border = BADGE_ROLES[category]
    return make_badge(
        t(_CATEGORY_LABEL_KEY[category]),
        background=background,
        foreground=foreground,
        border=border,
        font_size=FONT_SMALL,
        padding="0 6px",
        chip=False,
    )


def origin_badge(section: dict[str, Any]) -> Any:
    """Build the metadata / file-check pill for one section."""
    return make_badge(
        t("detail.response.kind_metadata")
        if section.get("kind") == "metadata"
        else t("detail.response.kind_file_check"),
        background="BADGE_NEUTRAL_BG",
        foreground="BADGE_NEUTRAL_TEXT",
        border="BADGE_NEUTRAL_BORDER",
        font_size=FONT_SMALL,
        padding="0 6px",
        chip=False,
    )


class AutoText(TimerOwnerMixin, QTextEdit):
    """A frameless editor that grows to fit its text.

    The letter is prose, not a form field: the text keeps the line
    height of body text and takes exactly the height its words need, so
    the page never leaves a scrollbar inside a scrollbar.

    An editor can carry a *lead*: the kind and section chips as formatted runs
    on the first line of the same document. They are part of the text, so a
    selection that starts on a chip and runs into the paragraph takes both,
    and Copy carries them (dv-u24z).
    """

    focused = Signal()
    heightChanged = Signal()

    def __init__(
        self,
        text: str = "",
        *,
        font_size: int = FONT_BODY,
        placeholder: str = "",
        mono: bool = False,
        min_height: int = 0,
        lead: list[tuple[str, str, str]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ResponseText")
        self.setPlaceholderText(placeholder)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setTabChangesFocus(True)
        self._lead_spec = list(lead or [])
        self._lead_plain = " · ".join(spec[0] for spec in self._lead_spec)
        self._min_height = max(0, min_height)
        self._fitting = False
        self.set_message(text)
        self.document().setDocumentMargin(0)
        set_sheet(self, "response_text", font_size, mono)
        if self._lead_spec:
            # The chips' inline formats are built from roles too, so a live
            # theme switch has to rebuild them (the sheet alone cannot).
            set_sheet(self, "response_lead")
        self.textChanged.connect(self._fit_height)
        self._owned_timer(0, self._fit_height)

    def set_message(self, text: str) -> None:
        """Replace the body, keeping the styled lead line (when there is one)."""
        from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor

        document = self.document()
        document.clear()
        cursor = QTextCursor(document)
        if self._lead_spec:
            for index, (label, background, foreground) in enumerate(self._lead_spec):
                if index:
                    cursor.insertText(" · ", QTextCharFormat())
                chip = QTextCharFormat()
                chip.setBackground(QColor(role(background)))
                chip.setForeground(QColor(role(foreground)))
                chip.setFontWeight(QFont.Weight.DemiBold)
                cursor.insertText(label, chip)
            cursor.insertBlock()
            body = QTextCharFormat()
            body.setForeground(QColor(role("TEXT_PRIMARY")))
            cursor.insertText(text, body)
        else:
            cursor.insertText(text)
        self.moveCursor(QTextCursor.MoveOperation.Start)
        # textChanged fires mid-rebuild, when the document is still half
        # written; refit once the whole paragraph is in place (a reset calls
        # this directly, with no later resize to correct the height).
        self._fit_height()

    def message(self) -> str:
        """Return the paragraph without the lead line."""
        text = self.toPlainText()
        if not self._lead_spec:
            return text
        first, _, rest = text.partition("\n")
        if first.strip() == self._lead_plain:
            return rest
        return text

    def _apply_lead_formats(self) -> None:
        """Rebuild the inline chip colours for the active theme."""
        if not self._lead_spec:
            return
        first = self.toPlainText().partition("\n")[0]
        if first.strip() != self._lead_plain:
            # The curator edited (or removed) the lead line. Prepending the
            # chips again would duplicate their words, so leave the document
            # exactly as they typed it.
            return
        self.blockSignals(True)
        try:
            self.set_message(self.message())
        finally:
            self.blockSignals(False)
        self._fit_height()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_height()

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        # The sheet's font-size arrives with the style polish, after the
        # first height fit; refit once it lands or the last line clips.
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._owned_timer(0, self._fit_height)

    def focusInEvent(self, event: QFocusEvent) -> None:
        super().focusInEvent(event)
        self.focused.emit()

    def _fit_height(self) -> None:
        if self._fitting:
            return
        self._fitting = True
        try:
            width = max(1, self.viewport().width())
            if width <= 1:
                # Not laid out yet: a one-pixel wrap would report a huge
                # height. The first real resize fits the row.
                return
            # The document layout's block rects are the real heights
            # (wrapped lines included), and there is no inner margin to add.
            layout = self.document().documentLayout()
            height = 0.0
            block = self.document().begin()
            while block.isValid():
                height += layout.blockBoundingRect(block).height()
                block = block.next()
            # The viewport is inset by the sheet's border and padding
            # (the grey editable outline), so the fitted height must
            # cover the document plus that chrome, measured from the
            # widget itself rather than restated here, plus the slack
            # the fractional block heights need.
            chrome = max(0, self.height() - self.viewport().height())
            fitted = max(self._min_height, int(height) + chrome + 2)
            if fitted != self.height():
                self.setFixedHeight(fitted)
                self.heightChanged.emit()
        except Exception:
            pass
        finally:
            self._fitting = False


class FindingCard(QFrame):
    """One recommendation card in the sidebar."""

    toggled = Signal(str, bool)
    reset_requested = Signal(str)
    move_requested = Signal(str, int)
    activated = Signal(str)
    hovered = Signal(object)

    def __init__(
        self,
        section: dict[str, Any],
        *,
        index: int,
        count: int,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ResponseFindingCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.section = section
        self._sid = str(section.get("id") or "")
        self._category = section_category(section)
        self._linked = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(category_badge(section))
        head.addWidget(origin_badge(section))
        head.addStretch(1)
        up = make_icon_button(
            "sort_ascending",
            t("detail.response.move_up"),
            accessible_name=t("detail.response.move_up"),
            size="sm",
        )
        up.setEnabled(index > 0)
        up.clicked.connect(lambda: self.move_requested.emit(self._sid, -1))
        head.addWidget(up)
        down = make_icon_button(
            "sort_descending",
            t("detail.response.move_down"),
            accessible_name=t("detail.response.move_down"),
            size="sm",
        )
        down.setEnabled(index < count - 1)
        down.clicked.connect(lambda: self.move_requested.emit(self._sid, 1))
        head.addWidget(down)
        self._toggle = ToggleSwitch()
        self._toggle.setAccessibleName(t("detail.response.finding_toggle_tip"))
        self._toggle.setToolTip(t("detail.response.finding_toggle_tip"))
        self._toggle.setChecked(bool(section.get("included")))
        self._toggle.toggled.connect(self._on_toggled)
        head.addWidget(self._toggle)
        lay.addLayout(head)

        field_row = QHBoxLayout()
        field_row.setSpacing(6)
        field_row.addWidget(
            make_text_label(
                str(section.get("field") or section.get("label") or ""),
                color="TEXT_PRIMARY",
                object_name="BodySM",
                wrap=True,
            ),
            1,
        )
        self._reset = make_action_button(
            t("detail.response.reset_finding"), kind="ghost", size="sm"
        )
        self._reset.setToolTip(t("detail.response.reset_finding_tip"))
        self._reset.clicked.connect(lambda: self.reset_requested.emit(self._sid))
        self._reset.setVisible(section_is_customized(section))
        field_row.addWidget(self._reset)
        lay.addLayout(field_row)

        preview = make_elided_label(section_text(section), object_name="CaptionSM")
        preview.setToolTip(section_text(section))
        lay.addWidget(preview)
        self._apply_face()

    def section_id(self) -> str:
        return self._sid

    def refresh_customized(self) -> None:
        """Show the per-card reset only while the paragraph is customized."""
        self._reset.setVisible(section_is_customized(self.section))

    def set_linked(self, linked: bool) -> None:
        if linked == self._linked:
            return
        self._linked = linked
        self._apply_face()

    def _apply_face(self) -> None:
        included = bool(self.section.get("included"))
        background = "SURFACE_CARD" if included else "SURFACE_SUBTLE"
        border = "ACCENT_PRIMARY" if self._linked else "BORDER_SUBTLE"
        set_sheet(
            self,
            "response_card",
            background,
            border,
            "solid" if included else "dashed",
        )

    def _on_toggled(self, checked: bool) -> None:
        self.section["included"] = checked
        self._apply_face()
        self.toggled.emit(self._sid, checked)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)
        self.activated.emit(self._sid)

    def enterEvent(self, event: Any) -> None:
        super().enterEvent(event)
        self.hovered.emit(self._sid)

    def leaveEvent(self, event: Any) -> None:
        super().leaveEvent(event)
        self.hovered.emit(None)
