"""Help pane: the live support bundle and a pointer to the docs.

The full curator guide — install, configure, run checks, respond and
export — is maintained on the docs site; this pane points there instead of
keeping a second, drifting copy of the text in the app. The support bundle
is built on demand (never cached): version, platform, paths, the connection
in use, the last-known identity and the tail of the communication log, with
the API token scrubbed — paste it into a support request as-is.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ui.i18n import t
from ui.links import DOCS_URL
from ui.support_bundle import build_support_bundle
from ui.widgets import (
    TimerOwnerMixin,
    make_action_button,
    make_body_label,
    make_page_heading,
    set_icon,
    set_sheet,
)


class HelpPane(TimerOwnerMixin, QWidget):
    """The support bundle action and a pointer to the docs site."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HelpPane")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        set_sheet(self, "page_background", ("HelpPane",))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(16)

        heading, _subtitle = make_page_heading(t("help.heading"))
        outer.addWidget(heading)

        card = QFrame()
        card.setObjectName("Card")
        set_sheet(card, "surface_frame", "SURFACE_CARD", "BORDER_SUBTLE", selector="QFrame#Card")
        body = QVBoxLayout(card)
        body.setContentsMargins(20, 20, 20, 20)
        body.setSpacing(12)

        intro = make_body_label(t("help.sub"))
        intro.setWordWrap(True)
        body.addWidget(intro)

        self._bundle_btn = make_action_button(t("help.support_bundle"), kind="primary")
        self._bundle_btn.setToolTip(t("help.support_bundle_tip"))
        self._bundle_btn.setAccessibleName(t("help.support_bundle"))
        self._bundle_btn.clicked.connect(self._copy_support_bundle)
        body.addWidget(self._bundle_btn, 0, Qt.AlignmentFlag.AlignLeft)

        links = QHBoxLayout()
        links.setSpacing(8)
        docs_btn = make_action_button(t("help.open_docs"), kind="secondary")
        docs_btn.setToolTip(t("help.open_docs_tip"))
        docs_btn.setAccessibleName(t("help.open_docs"))
        set_icon(docs_btn, "open_external")
        docs_btn.clicked.connect(self._open_docs)
        links.addWidget(docs_btn)
        trouble_btn = make_action_button(t("help.troubleshooting"), kind="secondary")
        trouble_btn.setToolTip(t("help.troubleshooting_tip"))
        trouble_btn.setAccessibleName(t("help.troubleshooting"))
        set_icon(trouble_btn, "open_external")
        trouble_btn.clicked.connect(lambda: self._open(f"{DOCS_URL}troubleshooting/"))
        links.addWidget(trouble_btn)
        links.addStretch(1)
        body.addLayout(links)

        outer.addWidget(card)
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
