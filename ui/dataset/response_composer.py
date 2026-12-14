"""The Response composer: finding cards beside one editable letter.

The two columns are built from real widgets - a ``ResponseRow`` per included
paragraph, a ``FindingCard`` per finding - so a switch, a reorder or a reset
is a layout change rather than a rewrite of one rich-text document. The
connector lines are painted by a mouse-transparent overlay above both
columns, never embedded in the text. The pieces themselves live in
``ui/dataset/response_findings.py``; this module owns the arrangement and
the interaction between them.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
    QShowEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QScrollArea,
    QScrollBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from curation.response_draft import render_parts, render_response
from ui.dataset.response_findings import (
    CATEGORIES,
    AutoText,
    FindingCard,
    ResponseRow,
    section_category,
    section_default,
    section_text,
)
from ui.i18n import t
from ui.theme import FONT_SMALL, role
from ui.widgets import (
    TimerOwnerMixin,
    ToggleSwitch,
    add_info_tip,
    make_action_button,
    make_badge,
    make_caption_label,
    make_card,
    make_combo,
    make_empty_state,
    make_icon_button,
    make_small_body_label,
)

#: Connector colour per severity (the arrow follows the finding).
_ARROW_ROLE: dict[str, str] = {
    "error": "TEXT_DANGER",
    "warning": "TEXT_WARNING",
    "required": "ACCENT_PRIMARY",
    "recommended": "ACCENT_TERTIARY",
}

#: Bound on the collapse re-anchor loop; the loop also stops on its own
#: once the row positions stop changing (see ``_settle_anchor``).
_SETTLE_ATTEMPTS = 90
#: The reflow is deferred (re-wraps arrive turns later), so unchanged
#: positions early on mean "not started", not "settled": minimum polls.
_SETTLE_MIN_POLLS = 12
#: Consecutive identical layout signatures required to call the reflow
#: settled; the exiting poll still restores first (dv-qcjj).
_SETTLE_STABLE_POLLS = 3
_SETTLE_INTERVAL_MS = 16

#: Scroll keys: while an anchor settles, any of these cancels it at once
#: (dv-y1kg) — the curator has taken the scroll position back.
_SCROLL_KEYS = frozenset(
    {
        Qt.Key.Key_Up,
        Qt.Key.Key_Down,
        Qt.Key.Key_PageUp,
        Qt.Key.Key_PageDown,
        Qt.Key.Key_Home,
        Qt.Key.Key_End,
    }
)


class ArrowOverlay(QWidget):
    """Mouse-transparent layer drawing one line per linked finding."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("ResponseArrowOverlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._links: list[tuple[QWidget, QWidget, str]] = []
        self._active: str | None = None
        self._enabled = True
        self.hide()

    def set_links(self, links: Sequence[tuple[QWidget, QWidget, str]]) -> None:
        self._links = list(links)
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
            for card, row, category in self._links:
                if not card.isVisible() or not row.isVisible():
                    continue
                self._draw_one(painter, card, row, category)
        finally:
            painter.end()

    def event(self, event: QEvent) -> bool:
        # The line colour is read from the role table at paint time, so a
        # live theme switch (a new palette) must repaint it.
        if event.type() == QEvent.Type.PaletteChange:
            self.update()
        return super().event(event)

    def _draw_one(self, painter: QPainter, card: QWidget, row: QWidget, category: str) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        card_point = card.mapTo(parent, QPoint(0, card.height() // 2))
        row_point = row.mapTo(parent, QPoint(row.width(), row.height() // 2))
        x1 = float(card_point.x()) - 1.0
        y1 = float(card_point.y())
        x2 = float(row_point.x()) + 2.0
        y2 = float(row_point.y())
        if x1 <= x2 + 24.0:
            return
        section_id = str(row.property("responseSectionId") or "")
        is_active = self._active is not None and self._active == section_id
        dimmed = self._active is not None and not is_active
        color = QColor(role(_ARROW_ROLE.get(category, "ACCENT_PRIMARY")))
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


class ResponseComposer(TimerOwnerMixin, QWidget):
    """The Response page's working area: letter on the left, findings right.

    Signals:
    - ``edited``: the curator typed in the letter (autosave/debounce).
    - ``changed``: structure changed (switch, reorder, reset) — persist now.
    - ``copy_requested`` / ``export_requested`` / ``regenerate_requested``.
    """

    edited = Signal()
    changed = Signal()
    copy_requested = Signal()
    export_requested = Signal()
    regenerate_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ResponseComposer")
        self._sections: list[dict[str, Any]] = []
        self._ruleset: dict[str, Any] = {}
        self._title = ""
        self._pid = ""
        self._header_text = ""
        self._footer_text = ""
        self._filter = "all"
        self._highlights = True
        self._collapsed = False
        self._scroll_generation = 0
        self._anchor_bar: QScrollBar | None = None
        self._anchor_filter_installed = False
        self._loading = False
        self._waiting = False
        self._cards: dict[str, FindingCard] = {}
        self._rows: dict[str, ResponseRow] = {}
        self._active: str | None = None

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        # The gutter carries the connector lines: too tight and each one
        # collapses into a stub. Both columns keep their own height.
        lay.setSpacing(28)
        lay.addWidget(self._build_letter(), 1, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self._build_sidebar(), 0, Qt.AlignmentFlag.AlignTop)
        self._arrows = ArrowOverlay(self)
        self._arrows.set_links([])

    # -- construction -------------------------------------------------------
    def _build_letter(self) -> QWidget:
        card, body, _title, header = make_card(t("detail.response.letter_title"))
        self._letter_card = card
        add_info_tip(
            header,
            t("detail.response.letter_tip"),
            name=t("detail.response.letter_title"),
        )
        self._collapse_show = make_icon_button(
            "sidebar_show",
            t("detail.response.expand_sidebar"),
            accessible_name=t("detail.response.expand_sidebar"),
            kind="secondary",
            size="sm",
        )
        self._collapse_show.clicked.connect(lambda: self.set_collapsed(False))
        self._collapse_show.setVisible(False)
        header.addWidget(self._collapse_show)

        self._header_edit = AutoText(
            "",
            placeholder=t("detail.response.letter_header_placeholder"),
            min_height=20,
        )
        self._header_edit.textChanged.connect(self._on_header_edited)
        body.addWidget(self._header_edit)

        self._rows_host = QWidget()
        self._rows_host.setObjectName("ResponseRowsHost")
        self._rows_host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._rows_lay = QVBoxLayout(self._rows_host)
        self._rows_lay.setContentsMargins(0, 0, 0, 0)
        self._rows_lay.setSpacing(4)
        body.addWidget(self._rows_host)

        # The empty letter is the shared empty/error block (dv-wmcp); the
        # "waiting for metadata" caption stays a caption, because that is a
        # loading state and this is not.
        self._empty = make_empty_state(
            "file-text",
            t("detail.response.letter_title"),
            t("detail.response.letter_empty"),
        )
        self._empty.setVisible(False)
        body.addWidget(self._empty)
        self._waiting_hint = make_caption_label(t("detail.response.letter_waiting"))
        self._waiting_hint.setObjectName("HintSM")
        self._waiting_hint.setVisible(False)
        body.addWidget(self._waiting_hint)
        self._footer_edit = AutoText(
            "",
            placeholder=t("detail.response.letter_footer_placeholder"),
            min_height=20,
        )
        self._footer_edit.textChanged.connect(self._on_footer_edited)
        body.addWidget(self._footer_edit)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        regen = make_action_button(t("detail.response.regenerate"), kind="ghost", size="sm")
        regen.setToolTip(t("detail.response.regenerate_tip"))
        regen.clicked.connect(self.regenerate_requested)
        footer.addWidget(regen)
        self._dirty_lbl = make_caption_label("", wrap=False)
        footer.addWidget(self._dirty_lbl)
        footer.addStretch(1)
        copy_btn = make_action_button(t("detail.response.copy"), kind="secondary", size="md")
        copy_btn.setToolTip(t("detail.response.composer_copy_tip"))
        copy_btn.clicked.connect(self.copy_requested)
        footer.addWidget(copy_btn)
        export_btn = make_action_button(t("detail.response.export"), kind="primary", size="md")
        export_btn.setToolTip(t("detail.response.export_tip"))
        # The sheet's padding fills the size hint exactly, which makes Qt
        # elide the trailing ellipsis; two pixels a side keep it whole.
        export_btn.setMinimumWidth(export_btn.sizeHint().width() + 6)
        export_btn.clicked.connect(self.export_requested)
        footer.addWidget(export_btn)
        body.addLayout(footer)
        return card

    def _build_sidebar(self) -> QWidget:
        card, body, _title, header = make_card(t("detail.response.recommendations"))
        self._sidebar_card = card
        card.setMinimumWidth(360)
        card.setMaximumWidth(420)
        card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Maximum)
        add_info_tip(
            header,
            t("detail.response.recommendations_tip"),
            name=t("detail.response.recommendations"),
        )
        self._count_badge = make_badge(
            "",
            background="BADGE_NEUTRAL_BG",
            foreground="BADGE_NEUTRAL_TEXT",
            border="BADGE_NEUTRAL_BORDER",
            font_size=FONT_SMALL,
            chip=False,
        )
        header.addWidget(self._count_badge)
        collapse = make_icon_button(
            "sidebar_hide",
            t("detail.response.collapse_sidebar"),
            accessible_name=t("detail.response.collapse_sidebar"),
            kind="secondary",
            size="sm",
        )
        collapse.clicked.connect(lambda: self.set_collapsed(True))
        # Kept reachable: the dataset sidebar's header is measured against
        # this sidebar (same band, same 32px toggle) by the parity tests.
        self._recommendations_collapse_btn = collapse
        header.addWidget(collapse)

        self._filter_combo = make_combo(
            [
                (t("detail.response.filter_all"), "all"),
                (t("detail.response.filter_error"), "error"),
                (t("detail.response.filter_warning"), "warning"),
                (t("detail.response.filter_required"), "required"),
                (t("detail.response.filter_recommended"), "recommended"),
            ],
            height=32,
            min_width=170,
            tip=t("detail.response.filter_tip"),
            accessible_name=t("detail.response.filter_label"),
        )
        self._filter_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        filter_row.addWidget(make_small_body_label(t("detail.response.filter_label")))
        filter_row.addWidget(self._filter_combo, 1)
        body.addLayout(filter_row)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        tools.addWidget(make_small_body_label(t("detail.response.link_highlights")))
        self._highlights_toggle = ToggleSwitch()
        self._highlights_toggle.setChecked(True)
        self._highlights_toggle.setToolTip(t("detail.response.link_highlights_tip"))
        self._highlights_toggle.setAccessibleName(t("detail.response.link_highlights"))
        self._highlights_toggle.toggled.connect(self.set_highlights)
        tools.addWidget(self._highlights_toggle)
        tools.addStretch(1)
        reset_all = make_action_button(
            t("detail.response.reset_templates"), kind="secondary", size="sm"
        )
        reset_all.setToolTip(t("detail.response.reset_templates_tip"))
        reset_all.clicked.connect(self.reset_templates)
        tools.addWidget(reset_all)
        body.addLayout(tools)

        self._cards_host = QWidget()
        self._cards_host.setObjectName("ResponseCardsHost")
        self._cards_host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self._cards_lay = QVBoxLayout(self._cards_host)
        self._cards_lay.setContentsMargins(0, 0, 0, 0)
        self._cards_lay.setSpacing(8)
        body.addWidget(self._cards_host)
        body.addStretch(1)
        return card

    # -- data ---------------------------------------------------------------
    def set_data(
        self,
        sections: list[dict[str, Any]],
        *,
        ruleset: dict[str, Any],
        title: str = "",
        persistent_id: str = "",
    ) -> None:
        """Bind a freshly built draft; the templates become the opening text."""
        self._sections = sections
        self._ruleset = dict(ruleset or {})
        self._title = title
        self._pid = persistent_id
        self._waiting = False
        header, footer = render_parts(self._ruleset, title, persistent_id)
        self._set_header(header)
        self._set_footer(footer)
        self._rebuild()

    def set_header_footer(self, header: str, footer: str) -> None:
        self._set_header(header)
        self._set_footer(footer)

    def _set_header(self, text: str) -> None:
        self._header_text = text
        self._loading = True
        try:
            self._header_edit.setPlainText(text)
        finally:
            self._loading = False

    def _set_footer(self, text: str) -> None:
        self._footer_text = text
        self._loading = True
        try:
            self._footer_edit.setPlainText(text)
        finally:
            self._loading = False

    def sections(self) -> list[dict[str, Any]]:
        return self._sections

    def section_order(self) -> list[str]:
        return [str(s.get("id") or "") for s in self._sections]

    def text(self) -> str:
        """Render the letter as Markdown, following the curator's edits."""
        return render_response(
            self._ruleset,
            self._sections,
            self._title,
            self._pid,
            header=self._header_text,
            footer=self._footer_text,
        )

    def saved_state(self) -> dict[str, Any]:
        """Everything the working copy restores (header, footer, paragraphs)."""
        return {
            "header": self._header_text,
            "footer": self._footer_text,
            "sections": {
                str(s.get("id") or ""): {
                    "message": section_text(s),
                    "included": bool(s.get("included")),
                }
                for s in self._sections
            },
        }

    def apply_saved_state(self, saved: Any) -> bool:
        """Restore a working copy onto the current sections. True if applied."""
        if not isinstance(saved, dict):
            return False
        applied = False
        header = saved.get("header")
        footer = saved.get("footer")
        if isinstance(header, str):
            self._set_header(header)
            applied = True
        if isinstance(footer, str):
            self._set_footer(footer)
            applied = True
        stored = saved.get("sections")
        if isinstance(stored, dict):
            for section in self._sections:
                entry = stored.get(str(section.get("id") or ""))
                if not isinstance(entry, dict):
                    continue
                message = entry.get("message")
                if isinstance(message, str):
                    section["message"] = message
                    applied = True
                included = entry.get("included")
                if isinstance(included, bool):
                    section["included"] = included
                    applied = True
        if applied:
            self._rebuild()
        return applied

    # -- rebuilds -----------------------------------------------------------
    def _rebuild(self) -> None:
        self._rebuild_rows()
        self._rebuild_cards()
        self._update_counts()
        self._update_arrow_links()

    def _clear_layout(self, layout: QVBoxLayout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            if item is None:
                continue
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _rebuild_rows(self) -> None:
        self._clear_layout(self._rows_lay)
        self._rows = {}
        included = 0
        for section in self._sections:
            sid = str(section.get("id") or "")
            row = ResponseRow(section)
            row.setProperty("responseSectionId", sid)
            row.focused.connect(self._on_row_focused)
            row.heightChanged.connect(self.schedule_arrows)
            row.editor.textChanged.connect(lambda s=sid: self._on_row_edited(s))
            self._rows[sid] = row
            # Add to the layout before showing: a parentless row that is shown
            # first paints for a frame as a top-level window at the default
            # geometry - the one-frame flicker on opening the page (dv-9kbg).
            self._rows_lay.addWidget(row)
            row.setVisible(bool(section.get("included")))
            if section.get("included"):
                included += 1
        self._update_empty()
        self.schedule_arrows()

    def _rebuild_cards(self) -> None:
        self._clear_layout(self._cards_lay)
        self._cards = {}
        total = len(self._sections)
        for index, section in enumerate(self._sections):
            sid = str(section.get("id") or "")
            card = FindingCard(section, index=index, count=total)
            card.toggled.connect(self._on_card_toggled)
            card.reset_requested.connect(self.reset_section)
            card.move_requested.connect(self.move_section)
            card.activated.connect(self._on_card_activated)
            card.hovered.connect(self._on_card_hovered)
            self._cards[sid] = card
            self._cards_lay.addWidget(card)
        self._apply_filter()
        self.schedule_arrows()

    def _apply_filter(self) -> None:
        index = self._filter_combo.findData(self._filter)
        if index >= 0 and index != self._filter_combo.currentIndex():
            self._filter_combo.blockSignals(True)
            try:
                self._filter_combo.setCurrentIndex(index)
            finally:
                self._filter_combo.blockSignals(False)
        for section in self._sections:
            sid = str(section.get("id") or "")
            card = self._cards.get(sid)
            if card is None:
                continue
            card.setVisible(self._filter == "all" or section_category(section) == self._filter)

    def _update_counts(self) -> None:
        total = len(self._sections)
        included = sum(1 for s in self._sections if s.get("included"))
        self._count_badge.setText(t("detail.response.active_count", included=included, total=total))

    def set_waiting(self, waiting: bool) -> None:
        """Say why the letter is empty: no metadata yet, or nothing to say."""
        self._waiting = bool(waiting)
        self._update_empty()

    def _update_empty(self) -> None:
        """One empty block for the two "nothing to say" letters (dv-wmcp)."""
        if self._waiting:
            # A loading state: the metadata has not arrived yet.
            self._waiting_hint.setVisible(True)
            self._empty.setVisible(False)
            return
        self._waiting_hint.setVisible(False)
        if not self._sections:
            self._empty.set_text(
                t("detail.response.letter_title"), t("detail.response.letter_none")
            )
            self._empty.setVisible(True)
            return
        included = any(s.get("included") for s in self._sections)
        self._empty.set_text(t("detail.response.letter_title"), t("detail.response.letter_empty"))
        self._empty.setVisible(not included)

    # -- interaction --------------------------------------------------------
    def _on_header_edited(self) -> None:
        if self._loading:
            return
        self._header_text = self._header_edit.toPlainText()
        self.edited.emit()

    def _on_footer_edited(self) -> None:
        if self._loading:
            return
        self._footer_text = self._footer_edit.toPlainText()
        self.edited.emit()

    def _on_row_edited(self, section_id: str) -> None:
        if self._loading:
            return
        section = self._section(section_id)
        row = self._rows.get(section_id)
        if section is None or row is None:
            return
        section["message"] = row.editor.message()
        card = self._cards.get(section_id)
        if card is not None:
            card.refresh_customized()
        self.edited.emit()

    def _on_card_toggled(self, section_id: str, checked: bool) -> None:
        section = self._section(section_id)
        if section is None:
            return
        section["included"] = checked
        row = self._rows.get(section_id)
        if row is not None:
            row.setVisible(checked)
        self._update_empty()
        self._update_counts()
        self.schedule_arrows()
        self.changed.emit()

    def move_section(self, section_id: str, delta: int) -> None:
        index = self._index_of(section_id)
        if index is None:
            return
        target = index + delta
        if target < 0 or target >= len(self._sections):
            return
        section = self._sections.pop(index)
        self._sections.insert(target, section)
        self._rebuild()
        self.changed.emit()

    def reset_section(self, section_id: str) -> None:
        section = self._section(section_id)
        if section is None:
            return
        section["message"] = section_default(section)
        row = self._rows.get(section_id)
        if row is not None:
            self._loading = True
            try:
                row.editor.set_message(section_text(section))
            finally:
                self._loading = False
        card = self._cards.get(section_id)
        if card is not None:
            card.refresh_customized()
        self.schedule_arrows()
        self.changed.emit()

    def reset_templates(self) -> None:
        for section in self._sections:
            section["message"] = section_default(section)
        header, footer = render_parts(self._ruleset, self._title, self._pid)
        self._set_header(header)
        self._set_footer(footer)
        self._rebuild()
        self.changed.emit()

    def set_filter(self, key: str) -> None:
        self._filter = key if key == "all" or key in CATEGORIES else "all"
        self._apply_filter()
        self.schedule_arrows()

    def _on_filter_changed(self, index: int) -> None:
        """Apply the severity chosen in the dropdown (dv-8n0q)."""
        key = self._filter_combo.itemData(index)
        self.set_filter(str(key) if key else "all")

    def set_highlights(self, enabled: bool) -> None:
        self._highlights = bool(enabled)
        if self._highlights_toggle.isChecked() != self._highlights:
            self._highlights_toggle.blockSignals(True)
            try:
                self._highlights_toggle.setChecked(self._highlights)
            finally:
                self._highlights_toggle.blockSignals(False)
        self._set_active(None)
        self._arrows.set_enabled(self._highlights)
        self.schedule_arrows()

    def set_collapsed(self, collapsed: bool) -> None:
        """Hide or show the recommendations column without moving the letter.

        Hiding the right column reflows the letter and shortens the page, so
        the scroll area keeps its pixel value and the viewport lands lower in
        the new document. The row that was at the top of the viewport is
        restored to the same place (dv-m2t8). When no row straddles the
        viewport top, there is nothing to re-anchor and the scroll position
        is left alone (dv-eyav). Scrolling during the settle window cancels
        the anchor immediately and keeps the curator's position (dv-y1kg).
        """
        collapsed = bool(collapsed)
        if collapsed == self._collapsed:
            return
        anchor = self._scroll_anchor()
        self._collapsed = collapsed
        self._sidebar_card.setVisible(not self._collapsed)
        self._collapse_show.setVisible(self._collapsed)
        self._set_active(None)
        self.schedule_arrows()
        if anchor is not None:
            # Hiding the column widens the letter, which rewraps every
            # AutoText and changes row heights over several event-loop turns.
            # A single singleShot(0) lands before that settles, so re-anchor
            # for as long as the row positions keep moving (dv-8l9j). A user
            # scroll during the window cancels the anchor at once (dv-y1kg).
            self._scroll_generation += 1
            generation = self._scroll_generation
            self._arm_scroll_cancel(anchor[0])
            self._owned_timer(0, lambda: self._settle_anchor(anchor, generation, _SETTLE_ATTEMPTS))

    def _settle_anchor(
        self,
        anchor: tuple[Any, QWidget, int],
        generation: int,
        attempts: int,
        previous: tuple[tuple[int, int], ...] | None = None,
        stable: int = 0,
        polls: int = 0,
    ) -> None:
        """Re-apply the scroll anchor until the reflow settles (dv-8l9j).

        Every poll restores first — including the exiting one — and the
        loop only stops after ``_SETTLE_MIN_POLLS`` polls with
        ``_SETTLE_STABLE_POLLS`` consecutive identical layout signatures.
        The old loop exited on the first pair of identical polls,
        without restoring: on the real page the second poll still
        preceded the deferred rewrap, so expanding left the anchored
        row 112px below the top with nothing left to correct it
        (dv-qcjj). Identical positions early on mean "not started
        yet", not "settled", hence the minimum poll count.
        """
        if generation != self._scroll_generation:
            # Cancelled by a user scroll or superseded by a newer toggle;
            # whoever owns the current generation handles the cleanup.
            return
        if attempts <= 0:
            self._restore_scroll(anchor)
            self._finish_anchor()
            return
        self._restore_scroll(anchor)
        positions = self._row_positions()
        stable = stable + 1 if positions == previous else 0
        polls += 1
        if polls >= _SETTLE_MIN_POLLS and stable >= _SETTLE_STABLE_POLLS:
            self._finish_anchor()
            return
        self._owned_timer(
            _SETTLE_INTERVAL_MS,
            lambda: self._settle_anchor(anchor, generation, attempts - 1, positions, stable, polls),
        )

    # -- user-scroll cancellation (dv-y1kg) ---------------------------------

    def _arm_scroll_cancel(self, bar: QScrollBar) -> None:
        """Watch ``bar`` (and wheel/keys in its scroll area) until settling ends.

        User intent only: ``sliderPressed``/``sliderMoved``/``actionTriggered``
        fire on drags and bar keyboard use, never on our programmatic
        ``setValue`` restores. Signals stay connected for the bar's lifetime
        and are inert while unarmed; the app event filter lives only for the
        settle window.
        """
        if self._anchor_bar is not bar:
            if self._anchor_bar is not None:
                old = self._anchor_bar
                for signal in (old.sliderPressed, old.sliderMoved, old.actionTriggered):
                    try:
                        signal.disconnect(self._cancel_anchor)
                    except (RuntimeError, TypeError):
                        pass
            bar.sliderPressed.connect(self._cancel_anchor)
            bar.sliderMoved.connect(self._cancel_anchor)
            bar.actionTriggered.connect(self._cancel_anchor)
            self._anchor_bar = bar
        if not self._anchor_filter_installed:
            app = QApplication.instance()
            if app is not None:
                app.installEventFilter(self)
                self._anchor_filter_installed = True

    def _cancel_anchor(self, *_args: Any) -> None:
        """Stop settling now, leaving the curator's scroll position untouched."""
        if self._anchor_bar is None:
            return
        self._scroll_generation += 1
        self._finish_anchor()

    def _finish_anchor(self) -> None:
        """Disarm the cancel watch (settle finished or was cancelled)."""
        self._anchor_bar = None
        if self._anchor_filter_installed:
            self._anchor_filter_installed = False
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if self._anchor_bar is not None and self._in_scroll_area(watched):
            etype = event.type()
            if etype == QEvent.Type.Wheel or (
                etype == QEvent.Type.KeyPress
                and isinstance(event, QKeyEvent)
                and event.key() in _SCROLL_KEYS
            ):
                self._cancel_anchor()
        return super().eventFilter(watched, event)

    def _in_scroll_area(self, widget: QObject) -> bool:
        area = self._scroll_area()
        if area is None or not isinstance(widget, QWidget):
            return False
        return widget is area or area.isAncestorOf(widget)

    def _scroll_area(self) -> QScrollArea | None:
        """Return the page scroll area this composer lives in, if any."""
        node = self.parentWidget()
        while node is not None:
            if isinstance(node, QScrollArea):
                return node
            node = node.parentWidget()
        return None

    def _scroll_anchor(self) -> tuple[Any, QWidget, int] | None:
        """(scrollbar, row, y) for the row at the top of the viewport.

        Everything is measured in the viewport's coordinates: it is the one
        widget both the rows and the viewport top can be mapped into. Only a
        row that straddles the viewport top (``y <= 0 <= y + height``) can
        be re-anchored at it; a row that starts below the top is not an
        anchor, or restoring would scroll the view down to it (dv-eyav).
        The row's own viewport ``y`` is captured with it: a natural scroll
        position almost never has the row exactly at y=0, and restoring to
        0 instead of the captured offset is itself the jump (dv-qcjj).
        """
        area = self._scroll_area()
        if area is None:
            return None
        viewport = area.viewport()
        bar = area.verticalScrollBar()
        best: tuple[Any, QWidget, int] | None = None
        best_y = 0
        for row in self._rows.values():
            if not row.isVisible() or not viewport.isAncestorOf(row):
                continue
            y = row.mapTo(viewport, QPoint(0, 0)).y()
            if y > 0 or y + row.height() <= 0:
                continue
            if best is None or y < best_y:
                best, best_y = (bar, row, y), y
        return best

    def _restore_scroll(self, anchor: tuple[Any, QWidget, int]) -> None:
        """Put the anchored row back at its captured viewport offset.

        The anchor was captured only when the row straddled the viewport
        top (``_scroll_anchor``), so restoring it to that same offset is
        correct in both directions: after the reflow the row may sit
        above the top (the column above it shrank) or below it (the
        letter header grew or the column above it taller). Refusing the
        below-top case left the view displaced by exactly that growth
        (expand: +16px, dv-r3x1); restoring to y=0 rather than the
        captured offset displaced it by the offset itself (dv-qcjj).
        """
        bar, row, offset = anchor
        try:
            area = self._scroll_area()
            viewport = area.viewport() if area is not None else None
            if viewport is None or not viewport.isAncestorOf(row):
                return
            y = row.mapTo(viewport, QPoint(0, 0)).y()
            delta = y - offset
            if delta:
                bar.setValue(max(0, bar.value() + delta))
        except Exception:
            pass

    def _row_positions(self) -> tuple[tuple[int, int], ...]:
        """Per-row ``(y in content coordinates, height)``.

        A row's viewport y shifts with the scrollbar value, so the
        scroll-independent position is ``y_viewport + scrollbar value``.
        The settle loop compares these to see whether the reflow
        (AutoText re-wraps) has settled. The trailing entry is the
        scrollbar range: a range shrink can clamp the bar after a
        restore, and that change must reset the settle loop's
        stability count rather than read as "settled" (dv-qcjj).
        """
        area = self._scroll_area()
        if area is None:
            return ()
        viewport = area.viewport()
        bar = area.verticalScrollBar()
        positions: list[tuple[int, int]] = []
        for row in self._rows.values():
            if not row.isVisible() or not viewport.isAncestorOf(row):
                continue
            y = row.mapTo(viewport, QPoint(0, 0)).y()
            positions.append((y + bar.value(), row.height()))
        positions.append((bar.maximum(), bar.pageStep()))
        return tuple(positions)

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_dirty(self, dirty: bool) -> None:
        self._dirty_lbl.setText(t("detail.response.edited") if dirty else "")

    def _on_card_activated(self, section_id: str) -> None:
        self._set_active(section_id)

    def _on_card_hovered(self, section_id: object) -> None:
        if not self._highlights:
            return
        self._set_active(section_id if isinstance(section_id, str) else None)

    def _on_row_focused(self, section_id: str) -> None:
        if not self._highlights:
            return
        self._set_active(section_id)

    def _set_active(self, section_id: str | None) -> None:
        self._active = section_id
        for sid, card in self._cards.items():
            card.set_linked(sid == section_id)
        for sid, row in self._rows.items():
            row.set_linked(sid == section_id)
        self._arrows.set_active(section_id)

    # -- arrows -------------------------------------------------------------
    def _update_arrow_links(self) -> None:
        links: list[tuple[QWidget, QWidget, str]] = []
        if not self._collapsed:
            for section in self._sections:
                if not section.get("included"):
                    continue
                sid = str(section.get("id") or "")
                card = self._cards.get(sid)
                row = self._rows.get(sid)
                if card is not None and row is not None:
                    links.append((card, row, section_category(section)))
        self._arrows.set_links(links)

    def schedule_arrows(self) -> None:
        self._owned_timer(0, self._sync_arrows)

    def _sync_arrows(self) -> None:
        self._update_arrow_links()
        self._arrows.sync()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.schedule_arrows()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.schedule_arrows()

    # -- helpers ------------------------------------------------------------
    def _section(self, section_id: str) -> dict[str, Any] | None:
        for section in self._sections:
            if str(section.get("id") or "") == section_id:
                return section
        return None

    def _index_of(self, section_id: str) -> int | None:
        for index, section in enumerate(self._sections):
            if str(section.get("id") or "") == section_id:
                return index
        return None
