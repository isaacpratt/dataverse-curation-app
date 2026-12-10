"""The one empty/error block (dv-wmcp).

Every section with nothing to show renders the shared card: an icon, a
title, one sentence and at most one action. Loading is a different state
and must not be routed through it.
"""

from __future__ import annotations

import os

from PySide6.QtWidgets import QFrame, QLabel, QPushButton

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_the_block_has_icon_title_body_and_one_action(qapp):
    from ui.widgets import EmptyStateCard, make_empty_state

    calls: list[str] = []
    card = make_empty_state(
        "database",
        "No datasets loaded yet",
        "Add an instance in Settings, then refresh.",
        "Open Settings",
        lambda: calls.append("open"),
    )
    assert isinstance(card, EmptyStateCard)
    assert isinstance(card, QFrame)
    assert card.objectName() == "EmptyStateCard"
    assert card.title_label.text() == "No datasets loaded yet"
    assert card.body_label.text() == "Add an instance in Settings, then refresh."
    action = card.action_button
    assert isinstance(action, QPushButton)
    assert action.text() == "Open Settings"
    action.click()
    assert calls == ["open"]
    card.deleteLater()
    qapp.processEvents()


def test_the_action_is_optional(qapp):
    from ui.widgets import make_empty_state

    card = make_empty_state("clock", "No changes yet", "The comparison appears later.")
    assert card.action_button is None
    card.set_action("Reload", lambda: None)
    assert card.action_button is not None
    card.deleteLater()
    qapp.processEvents()


def test_the_words_can_be_rewritten_in_place(qapp):
    from ui.widgets import make_empty_state

    card = make_empty_state("database", "Restoring…", "Painting the last session.")
    card.set_text("No datasets in this collection", "Check the alias in Settings.")
    assert card.title_label.text() == "No datasets in this collection"
    assert card.body_label.text() == "Check the alias in Settings."
    card.deleteLater()
    qapp.processEvents()


def test_the_dashboard_uses_the_shared_block(win, qapp):
    """The first-run card is the shared component, not a private copy."""
    from ui.widgets import EmptyStateCard

    card = win._dashboard._empty_card
    assert isinstance(card, EmptyStateCard)
    assert card is win._dashboard._empty_overlay.findChild(EmptyStateCard)
    assert win._dashboard._empty_head is card.title_label
    win._dashboard._update_empty_state()
    assert isinstance(win._dashboard._empty_head, QLabel)


def test_the_file_manifest_uses_the_shared_block(qapp, tmp_path):
    from curation.config import Config
    from ui.dataset import DatasetDetailView
    from ui.widgets import EmptyStateCard

    cfg = Config()
    cfg.dataverse.base_url = "https://example.invalid"
    cfg.app.workspace = tmp_path
    view = DatasetDetailView(cfg, "doi:10.5072/FK2/EMPTY", "Empty files", cached_inventory=[])
    view.show()
    for _ in range(6):
        qapp.processEvents()
    try:
        card = view._file_empty
        assert isinstance(card, EmptyStateCard)
        assert card.isVisibleTo(view), "a dataset with no files shows the block"
        assert not view._file_tree.isVisibleTo(view)
    finally:
        view.close()
        view.deleteLater()
        qapp.processEvents()


def test_loading_is_not_an_empty_state(qapp):
    """The response letter's "waiting for metadata" stays a caption."""
    from ui.dataset.response_composer import ResponseComposer

    composer = ResponseComposer()
    composer.set_waiting(True)
    assert composer._waiting_hint.isVisibleTo(composer)
    assert not composer._empty.isVisibleTo(composer)
    composer.deleteLater()
    qapp.processEvents()


def test_the_gallery_shows_the_block(gallery_without_app_theme, qapp):
    from ui.gallery import build_gallery
    from ui.widgets import EmptyStateCard

    window = build_gallery()
    window.show()
    for _ in range(3):
        qapp.processEvents()
    cards = window.findChildren(EmptyStateCard)
    assert len(cards) >= 2, "the gallery shows the block with and without an action"
    assert any(card.action_button is not None for card in cards)
    assert any(card.action_button is None for card in cards)
    window.close()


def test_the_dashboard_empty_state_is_never_a_loading_state(win, qapp, monkeypatch):
    """A running crawl is loading: the block stays hidden (dv-wmcp)."""
    dash = win._dashboard
    monkeypatch.setattr(dash, "_all_datasets", [])
    monkeypatch.setattr(dash, "_restoring", False)
    monkeypatch.setattr(dash, "_crawl_banner", None)

    class _Running:
        def isRunning(self):
            return True

    monkeypatch.setattr(dash, "_worker", _Running())
    dash._update_empty_state()
    assert not dash._empty_overlay.isVisible(), "a crawl in flight is not an empty queue"
