"""Help pane: one pointer to the published documentation site (dv-cnuv).

The in-app searchable index was retired with dv-cnuv: the curator guide is
Markdown in ``docs/`` and published by Zensical, so Help links out instead
of keeping a second copy that could drift.
"""

from typing import Any

from PySide6.QtWidgets import QLineEdit, QPushButton

from ui.i18n import t
from ui.links import DOCS_URL, RELEASES_URL


def _buttons(pane: Any) -> dict[str, QPushButton]:
    return {btn.text(): btn for btn in pane.findChildren(QPushButton)}


def test_help_pane_offers_the_docs_site(win):
    win._show_help()
    try:
        pane = win._ensure_help()
        assert pane.objectName() == "HelpPane"
        buttons = _buttons(pane)
        assert t("help.open_docs") in buttons
        assert t("help.troubleshooting") in buttons
        assert t("help.release_notes") in buttons
    finally:
        win._show_dashboard()


def test_help_pane_has_no_in_app_search(win):
    """The retired index left no search field or result list behind."""
    win._show_help()
    try:
        pane = win._ensure_help()
        assert pane.findChildren(QLineEdit) == []
        assert not hasattr(pane, "visible_entry_count")
    finally:
        win._show_dashboard()


def test_help_buttons_open_the_published_urls(win, monkeypatch):
    opened: list[str] = []

    class _FakeDesktop:
        @staticmethod
        def openUrl(url: Any) -> None:
            opened.append(url.toString())

    monkeypatch.setattr("ui.help_page.QDesktopServices", _FakeDesktop)
    win._show_help()
    try:
        pane = win._ensure_help()
        buttons = _buttons(pane)
        buttons[t("help.open_docs")].click()
        buttons[t("help.troubleshooting")].click()
        buttons[t("help.release_notes")].click()
    finally:
        win._show_dashboard()
    assert opened == [DOCS_URL, f"{DOCS_URL}troubleshooting/", RELEASES_URL]
