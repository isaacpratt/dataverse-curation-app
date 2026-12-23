"""Help pane: the things a curator looks for mid-task (mockup B).

Section one, Documentation: a pointer to the published curator guide —
the app does not keep a second, drifting copy of the guide in-process.
Section two, Report a problem: a one-click support bundle (rebuilt at
click time, never cached, never carrying the API token), a jump to the
request/response log, and a link to the issue tracker. Section three,
Keyboard shortcuts: the same grouped map the ``?`` overlay shows, built
from the same live command registry (dv-62fo).

The pane is hosted inside the Settings card. Its one command is a signal
(``openLogRequested``); the host window wires it to the log page it owns.
The command registry comes in through :meth:`set_command_provider` and is
refreshed every time the pane is shown, so the map reflects the commands
that exist right now.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QShowEvent
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ui.command_palette import build_shortcut_grid
from ui.commands import CommandRegistry
from ui.i18n import t
from ui.links import DOCS_URL, ISSUES_URL
from ui.support_bundle import build_support_bundle
from ui.theme import FIELD_GAP
from ui.widgets import (
    TimerOwnerMixin,
    make_action_button,
    make_body_label,
    make_caption_label,
    make_icon_text_button,
    make_page_section_heading,
    set_icon,
    set_sheet,
)


class HelpPane(TimerOwnerMixin, QWidget):
    """The docs pointer, the support-bundle action and the map (mockup B)."""

    #: The user asked to open the communication log.
    openLogRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HelpPane")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        set_sheet(self, "page_background", ("HelpPane",))

        #: Builds the live command registry for the shortcut map; None until
        #: the host window provides itself (tests and the layout probe build
        #: the pane without one).
        self._registry_provider: Callable[[], CommandRegistry] | None = None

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
        issue_btn = make_action_button(t("help.report_issue"), kind="link")
        set_icon(issue_btn, "open_external")
        issue_btn.setToolTip(t("help.report_issue_tip"))
        issue_btn.setAccessibleName(t("help.report_issue"))
        issue_btn.clicked.connect(lambda: self._open(ISSUES_URL))
        actions_row.addWidget(issue_btn)
        actions_row.addStretch(1)
        outer.addLayout(actions_row)

        # -- Keyboard shortcuts ------------------------------------------
        outer.addWidget(make_page_section_heading(t("help.shortcuts_heading")))
        # The map is rebuilt live; a zero-margin holder lets the swap happen
        # without disturbing the page rhythm (dv-62fo).
        self._shortcuts_box = QWidget(self)
        self._shortcuts_lay = QVBoxLayout(self._shortcuts_box)
        self._shortcuts_lay.setContentsMargins(0, 0, 0, 0)
        self._shortcuts_lay.setSpacing(0)
        outer.addWidget(self._shortcuts_box)
        outer.addWidget(make_caption_label(t("command.shortcuts.hint")))

        outer.addStretch(1)

    # -- the live shortcut map ------------------------------------------

    def set_command_provider(self, provider: Callable[[], CommandRegistry] | None) -> None:
        """Point the map at the caller's live command registry (dv-62fo)."""
        self._registry_provider = provider
        self._refresh_shortcuts()

    def showEvent(self, event: QShowEvent) -> None:
        """Re-draw the map so it reflects the commands that exist now."""
        super().showEvent(event)
        self._refresh_shortcuts()

    def _refresh_shortcuts(self) -> None:
        """Swap in a freshly built shortcut grid from the registry."""
        registry = (
            self._registry_provider() if self._registry_provider is not None else CommandRegistry()
        )
        while self._shortcuts_lay.count():
            item = self._shortcuts_lay.takeAt(0)
            if item is not None:
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
        grid = build_shortcut_grid(registry, self._shortcuts_box)
        self._shortcuts_lay.addWidget(grid)
        # An empty registry (a pane built without a provider, or one whose
        # commands carry no chords) yields an empty grid box; hide it so the
        # section keeps the shared rhythm - heading then hint at one
        # FIELD_GAP, not a doubled gap around an empty holder (dv-62fo).
        inner = grid.layout()
        self._shortcuts_box.setVisible(inner is not None and inner.count() > 0)

    def _copy_support_bundle(self) -> None:
        """Rebuild the bundle from live state and put it on the clipboard."""
        from PySide6.QtGui import QGuiApplication

        try:
            bundle = build_support_bundle(None)
        except Exception:
            bundle = ""
        if not bundle:
            return
        try:
            QGuiApplication.clipboard().setText(bundle)
        except Exception:
            return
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
