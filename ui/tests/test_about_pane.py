"""About pane: no Back button, no diagnostics, and a release changelog.

The changelog reads the GitHub releases feed (dv-s5d2); tests inject the
outcome so nothing here touches the network.
"""

from typing import Any

from PySide6.QtWidgets import QLabel, QPushButton

from ui.i18n import t
from ui.links import RELEASES_URL


def _pane(win: Any) -> Any:
    return win._ensure_about()


def test_about_has_no_close_button_or_diagnostics(win):
    pane = _pane(win)
    texts = {btn.text() for btn in pane.findChildren(QPushButton)}
    assert "Close" not in texts
    assert not hasattr(pane, "_copy_diagnostics")
    labels = {lbl.text() for lbl in pane.findChildren(QLabel)}
    assert t("about.diagnostics") not in labels
    assert not hasattr(pane, "discarded")


def test_changelog_renders_release_notes(win):
    pane = _pane(win)
    pane._on_changelog_loaded(
        {
            "status": "fresh",
            "fetched_at": 1000,
            "releases": [
                {
                    "version": "v1.4.0",
                    "title": "v1.4.0",
                    "published": "2026-11-30",
                    "body": "**Response composer** is now the default.",
                    "url": RELEASES_URL,
                }
            ],
        }
    )
    shown = pane._changelog.toPlainText()
    assert "v1.4.0" in shown
    assert "2026-11-30" in shown
    assert "Response composer" in shown


def test_changelog_offline_state_is_graceful(win):
    pane = _pane(win)
    pane._on_changelog_loaded({"status": "unavailable", "releases": [], "fetched_at": None})
    assert pane._changelog.toPlainText() == t("about.changelog.offline")


def test_changelog_empty_state_is_graceful(win):
    pane = _pane(win)
    pane._on_changelog_loaded({"status": "fresh", "releases": [], "fetched_at": 1000})
    assert pane._changelog.toPlainText() == t("about.changelog.empty")


def test_changelog_loads_once_on_first_show(qapp, monkeypatch):
    from ui.about_pane import AboutPane

    pane = AboutPane()
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(pane, "_start_changelog_load", lambda **kw: calls.append(kw))
    pane.show()
    qapp.processEvents()
    pane.show()  # a second show must not refetch
    qapp.processEvents()
    assert calls == [{}]
    pane.close()
    pane.deleteLater()
