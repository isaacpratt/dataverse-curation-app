"""Help pane: links out to the published documentation site.

The full curator guide — install, configure, run checks, respond and
export — is maintained on the docs site. The pane points there instead
of keeping a second, drifting copy of the text in the app.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from ui.i18n import t
from ui.links import DOCS_URL, RELEASES_URL
from ui.widgets import (
    make_action_button,
    make_body_label,
    make_page_heading,
    set_icon,
    set_sheet,
)


class HelpPane(QWidget):
    """A short pointer to the docs site (the full guide lives there)."""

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

        docs_btn = make_action_button(t("help.open_docs"), kind="primary")
        docs_btn.setToolTip(t("help.open_docs_tip"))
        docs_btn.setAccessibleName(t("help.open_docs"))
        set_icon(docs_btn, "open_external")
        docs_btn.clicked.connect(self._open_docs)
        body.addWidget(docs_btn, 0, Qt.AlignmentFlag.AlignLeft)

        links = QHBoxLayout()
        links.setSpacing(8)
        for text, tip, url in (
            (
                t("help.troubleshooting"),
                t("help.troubleshooting_tip"),
                f"{DOCS_URL}troubleshooting/",
            ),
            (t("help.release_notes"), t("help.release_notes_tip"), RELEASES_URL),
        ):
            btn = make_action_button(text, kind="secondary")
            btn.setToolTip(tip)
            btn.setAccessibleName(text)
            set_icon(btn, "open_external")
            btn.clicked.connect(lambda _checked=False, target=url: self._open(target))
            links.addWidget(btn)
        links.addStretch(1)
        body.addLayout(links)

        outer.addWidget(card)
        outer.addStretch(1)

    def _open_docs(self) -> None:
        self._open(DOCS_URL)

    @staticmethod
    def _open(url: str) -> None:
        try:
            QDesktopServices.openUrl(QUrl(url))
        except Exception:
            pass
