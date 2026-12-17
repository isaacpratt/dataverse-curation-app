"""Help pane: the live support bundle and a pointer to the docs site.

The in-app searchable index was retired with dv-cnuv; the support bundle
(dv-9a40) is rebuilt at click time and copied to the clipboard, and the
page links out to the published guide instead of mirroring it.
"""

from typing import Any

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLineEdit, QPushButton

from ui.i18n import t
from ui.links import DOCS_URL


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
        assert t("help.support_bundle") in buttons
        assert "Release notes" not in buttons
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
    finally:
        win._show_dashboard()
    assert opened == [DOCS_URL, f"{DOCS_URL}troubleshooting/"]


def test_support_bundle_button_copies_a_token_free_bundle(win, monkeypatch):
    win._show_help()
    try:
        pane = win._ensure_help()
        copied: list[str] = []
        monkeypatch.setattr(
            QGuiApplication, "clipboard", lambda: type("CB", (), {"setText": copied.append})()
        )
        buttons = _buttons(pane)
        monkeypatch.setattr(
            "ui.help_page.build_support_bundle",
            lambda config=None, **kwargs: "version: 1.2.3\nidentity: x",
        )
        buttons[t("help.support_bundle")].click()
        assert copied == ["version: 1.2.3\nidentity: x"]
        assert buttons[t("help.support_bundle")].text() == t("help.support_copied")
    finally:
        win._show_dashboard()
