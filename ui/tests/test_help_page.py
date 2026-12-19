"""Help pane: the live support bundle, a pointer to the docs site, and the map.

The in-app searchable index was retired with dv-cnuv; the support bundle
(dv-9a40) is rebuilt at click time and copied to the clipboard, and the
page links out to the published guide instead of mirroring it. The
keyboard-shortcut map (dv-62fo) is the same grouped grid the ``?`` overlay
shows, built from the same live command registry.
"""

from typing import Any

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton

from ui.i18n import t
from ui.links import DOCS_URL, ISSUES_URL


def _buttons(pane: Any) -> dict[str, QPushButton]:
    return {btn.text(): btn for btn in pane.findChildren(QPushButton)}


def _labels(pane: Any) -> list[str]:
    return [label.text() for label in pane.findChildren(QLabel)]


def test_help_pane_offers_the_docs_site(win):
    win._show_help()
    try:
        pane = win._ensure_help()
        assert pane.objectName() == "HelpPane"
        buttons = _buttons(pane)
        assert t("help.open_docs") in buttons
        assert t("help.troubleshooting") in buttons
        assert t("help.support_bundle") in buttons
        assert t("help.report_issue") in buttons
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
        buttons[t("help.report_issue")].click()
    finally:
        win._show_dashboard()
    assert opened == [DOCS_URL, f"{DOCS_URL}troubleshooting/", ISSUES_URL]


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


def test_support_bundle_button_does_not_claim_copied_on_empty_bundle(win, monkeypatch):
    """An empty bundle (a failed build) must not flash a false 'Copied' (audit)."""
    win._show_help()
    try:
        pane = win._ensure_help()
        # The session win is shared, so a sibling test may have left the
        # shared button showing "Copied"; find it by its stable accessible
        # name and reset the label so this test is order-independent.
        bundle = next(
            btn
            for btn in pane.findChildren(QPushButton)
            if btn.accessibleName() == t("help.support_bundle")
        )
        bundle.setText(t("help.support_bundle"))
        touched: list[str] = []
        monkeypatch.setattr(
            QGuiApplication, "clipboard", lambda: type("CB", (), {"setText": touched.append})()
        )
        monkeypatch.setattr(
            "ui.help_page.build_support_bundle",
            lambda config=None, **kwargs: "",
        )
        bundle.click()
        assert touched == []
        assert bundle.text() == t("help.support_bundle")
    finally:
        win._show_dashboard()


def test_help_pane_renders_the_live_shortcut_map(win):
    """The map on the Help page lists every chorded command, from the live registry."""
    win._show_help()
    try:
        pane = win._ensure_help()
        assert t("help.shortcuts_heading") in _labels(pane)
        registry = win.command_registry()
        labels = _labels(pane)
        for command in registry.commands:
            if command.shortcut:
                assert command.shortcut in labels, command.id
                assert command.label in labels, command.id
    finally:
        win._show_dashboard()


def test_report_problem_row_has_no_question_mark_button(win):
    """The old 'Keyboard shortcuts ?' button is gone from the actions row (dv-62fo)."""
    win._show_help()
    try:
        pane = win._ensure_help()
        buttons = _buttons(pane)
        assert t("help.report_issue") in buttons
        assert not any(label.endswith(" ?") for label in buttons)
    finally:
        win._show_dashboard()
