"""Help pane: the two things a curator looks for mid-task (mockup B).

Section one, Documentation: a pointer to the published curator guide —
the app does not keep a second, drifting copy of the guide in-process.
Section two, Report a problem: a one-click support bundle (rebuilt at
click time, never cached, never carrying the API token), a jump to the
request/response log, and the keyboard-shortcut map.

The pane is hosted inside the Settings card. Its two commands are signals
(``openLogRequested`` / ``showShortcutsRequested``); the host window wires
them to the log page and the shortcut overlay it owns.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ui.i18n import t
from ui.links import DOCS_URL
from ui.support_bundle import build_support_bundle
from ui.theme import FIELD_GAP
from ui.widgets import (
    TimerOwnerMixin,
    make_action_button,
    make_body_label,
    make_icon_text_button,
    make_page_section_heading,
    set_sheet,
)


class HelpPane(TimerOwnerMixin, QWidget):
    """The documentation pointer and the support-bundle action (mockup B)."""

    #: The user asked to open the communication log.
    openLogRequested = Signal()
    #: The user asked to see the keyboard shortcut map.
    showShortcutsRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HelpPane")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        set_sheet(self, "page_background", ("HelpPane",))

        outer = QVBoxLayout(self)
        # No page-level inset: the host card already pads the page (dv-sf2d).
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(FIELD_GAP)

        # -- Documentation ---------------------------------------------
        outer.addWidget(make_page_section_heading(t("help.docs_heading")))
        docs_body = make_body_label(t("help.docs_body"))
        outer.addWidget(docs_body)
        docs_row = QHBoxLayout()
        docs_row.setContentsMargins(0, 0, 0, 0)
        docs_row.setSpacing(8)
        docs_btn = make_icon_text_button(
            t("help.open_docs"),
            "open_external",
            kind="secondary",
        )
        docs_btn.setToolTip(t("help.open_docs_tip"))
        docs_btn.setAccessibleName(t("help.open_docs"))
        docs_btn.clicked.connect(self._open_docs)
        docs_row.addWidget(docs_btn)
        trouble_btn = make_icon_text_button(
            t("help.troubleshooting"),
            "open_external",
            kind="secondary",
        )
        trouble_btn.setToolTip(t("help.troubleshooting_tip"))
        trouble_btn.setAccessibleName(t("help.troubleshooting"))
        trouble_btn.clicked.connect(lambda: self._open(f"{DOCS_URL}troubleshooting/"))
        docs_row.addWidget(trouble_btn)
        docs_row.addStretch(1)
        outer.addLayout(docs_row)

        # -- Report a problem -------------------------------------------
        outer.addWidget(make_page_section_heading(t("help.problem_heading")))
        problem_body = make_body_label(t("help.problem_body"))
        outer.addWidget(problem_body)
        actions_row = QHBoxLayout()
        actions_row.setContentsMargins(0, 0, 0, 0)
        actions_row.setSpacing(8)
        # Mockup B: the one primary action sits where a user in trouble
        # will look first.
        self._bundle_btn = make_action_button(t("help.support_bundle"), kind="primary")
        self._bundle_btn.setToolTip(t("help.support_bundle_tip"))
        self._bundle_btn.setAccessibleName(t("help.support_bundle"))
        self._bundle_btn.clicked.connect(self._copy_support_bundle)
        actions_row.addWidget(self._bundle_btn)
        log_btn = make_icon_text_button(
            t("help.open_log"),
            "square-text",
            kind="secondary",
        )
        log_btn.setToolTip(t("help.open_log_tip"))
        log_btn.setAccessibleName(t("help.open_log"))
        log_btn.clicked.connect(self.openLogRequested)
        actions_row.addWidget(log_btn)
        shortcuts_btn = make_action_button(t("help.keyboard_shortcuts"), kind="secondary")
        shortcuts_btn.setToolTip(t("help.keyboard_shortcuts_tip"))
        shortcuts_btn.setAccessibleName(t("help.keyboard_shortcuts"))
        shortcuts_btn.clicked.connect(self.showShortcutsRequested)
        actions_row.addWidget(shortcuts_btn)
        actions_row.addStretch(1)
        outer.addLayout(actions_row)

        outer.addStretch(1)

    def _copy_support_bundle(self) -> None:
        """Rebuild the bundle from live state and put it on the clipboard."""
        from PySide6.QtGui import QGuiApplication

        try:
            bundle = build_support_bundle(None)
        except Exception:
            bundle = ""
        if bundle:
            try:
                QGuiApplication.clipboard().setText(bundle)
            except Exception:
                pass
        original = t("help.support_bundle")
        self._bundle_btn.setText(t("help.support_copied"))
        self._owned_timer(1500, lambda: self._restore_bundle_button(original))

    def _restore_bundle_button(self, text: str) -> None:
        try:
            self._bundle_btn.setText(text)
        except RuntimeError:
            pass

    def _open_docs(self) -> None:
        self._open(DOCS_URL)

    @staticmethod
    def _open(url: str) -> None:
        try:
            QDesktopServices.openUrl(QUrl(url))
        except Exception:
            pass
