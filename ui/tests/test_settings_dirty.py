"""Settings autosave: edits persist without a Save button (dv-l8wf).

Everything here is offscreen and network-free: token is blank unless a
test sets one, the package size worker is stubbed out, and theme
application is stubbed (the real switch repaints the whole app).
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from PySide6.QtGui import QCloseEvent

PRESET = "Borealis Demo \u2014 demo.borealisdata.ca"
CUSTOM = "Custom\u2026"


@pytest.fixture
def pane(qapp, tmp_path, monkeypatch):
    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_start_size_worker", lambda self: None)
    # Theme application repaints every live widget; these tests are about
    # persistence, not painting.
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    cfg = Config()
    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = ""
    cfg.dataverse.collection = "dv"
    cfg.app.workspace = tmp_path
    cfg.app.tesseract = ""
    cfg.app.exiftool = ""
    widget = SettingsPane(cfg)
    yield widget
    widget.deleteLater()


@pytest.fixture
def window(win):
    """Yield the shared MainWindow with a clean, offline Settings pane."""
    pane = win._ensure_settings()
    token = pane._config.dataverse.api_token
    pane._config.dataverse.api_token = ""
    pane.reload()
    win._show_pane("settings")
    yield win, pane
    pane.reload()
    win._show_dashboard()
    pane._config.dataverse.api_token = token


def _flush(pane, qapp) -> None:
    pane._flush_autosave()
    for _ in range(3):
        qapp.processEvents()


def test_trailing_slash_is_not_a_change(pane):
    pane.url_edit.setText("https://demo.borealisdata.ca/")
    assert not pane.has_unsaved_changes()


def test_has_unsaved_changes_is_pure_and_writes_nothing(pane, monkeypatch):
    writes = []
    monkeypatch.setattr(pane._config, "save", lambda *a, **k: writes.append(k))
    pane.token_edit.setText("a-token")
    assert pane.has_unsaved_changes()
    assert writes == [], "has_unsaved_changes must not flush to disk"
    pane._flush_autosave()
    assert writes == [{"store_token": True}]
    assert not pane.has_unsaved_changes()


def test_no_save_or_revert_button_remains(pane):
    assert not hasattr(pane, "_footer")
    assert not hasattr(pane, "_save_btn")
    assert not hasattr(pane, "_revert_btn")
    assert pane._save_status is not None


def test_edit_autosaves_without_pressing_anything(pane, qapp, monkeypatch):
    writes = []
    monkeypatch.setattr(pane._config, "save", lambda *a, **k: writes.append(k))
    pane.url_edit.setText("https://example.org")
    # Pending until the debounce/flush runs; nothing written yet.
    assert writes == []
    _flush(pane, qapp)
    assert writes == [{"store_token": True}]
    assert pane._config.dataverse.base_url == "https://example.org"
    assert not pane.has_unsaved_changes()
    assert "Saved" in pane._save_status.text()


def test_editing_finished_flushes_immediately(pane, qapp, monkeypatch):
    writes = []
    monkeypatch.setattr(pane._config, "save", lambda *a, **k: writes.append(1))
    pane.token_edit.setText("a-token")
    pane.token_edit.editingFinished.emit()
    assert writes == [1]
    assert pane._config.dataverse.api_token == "a-token"


@pytest.mark.parametrize(
    ("attr", "value"),
    [
        ("token_edit", "a-token"),
        ("subtree_edit", "another"),
        ("workspace_edit", "D:/tmp/workspace"),
    ],
)
def test_each_field_autosaves_and_clears(pane, qapp, attr, value):
    edit = getattr(pane, attr)
    original = edit.text()
    edit.setText(value)
    assert pane._snapshot() != pane._baseline, attr
    _flush(pane, qapp)
    assert not pane.has_unsaved_changes(), attr
    edit.setText(original)
    _flush(pane, qapp)
    assert not pane.has_unsaved_changes(), attr


def test_tool_path_change_autosaves(pane, qapp):
    pane._tool_paths["tesseract"] = "C:/tools/tesseract.exe"
    pane._flush_autosave()
    assert pane._config.app.tesseract == "C:/tools/tesseract.exe"
    assert not pane.has_unsaved_changes()


def test_preset_change_autosaves_the_rewritten_url(pane, qapp, tmp_path, monkeypatch):
    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_start_size_worker", lambda self, **_kw: None)
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    cfg = Config()
    cfg.dataverse.base_url = "https://example.org"
    cfg.dataverse.api_token = ""
    cfg.app.workspace = tmp_path
    widget = SettingsPane(cfg)
    try:
        assert widget.preset_combo.currentText() == CUSTOM
        widget.preset_combo.setCurrentText(PRESET)
        _flush(widget, qapp)
        assert cfg.dataverse.base_url == "https://demo.borealisdata.ca"
        assert not widget.has_unsaved_changes()
    finally:
        widget.deleteLater()


def test_theme_toggle_persists_immediately_and_survives_readback(pane, qapp, tmp_path):
    from curation.config import Config

    path = tmp_path / "config.json"
    pane._config.source_path = path
    pane.theme_toggle.setChecked(True)
    _flush(pane, qapp)
    assert pane._config.app.theme_mode == "dark"
    reloaded = Config.load(path)
    assert reloaded.app.theme_mode == "dark"
    pane.theme_toggle.setChecked(False)
    _flush(pane, qapp)
    assert Config.load(path).app.theme_mode == "light"


def test_theme_only_save_skips_the_credential_store(pane, monkeypatch):
    """A theme-only change must not pay the keyring/ACL write (dv-l8wf)."""
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(pane._config, "save", lambda *a, **k: seen.append(k))
    pane.token_edit.setText("tok")  # baseline first: token now stored
    pane._flush_autosave()
    seen.clear()
    start = time.perf_counter()
    pane.theme_toggle.setChecked(True)
    elapsed_ms = (time.perf_counter() - start) * 1000
    # Flush inside the toggle already persisted; the save took the fast path.
    assert seen == [{"store_token": False}], seen
    assert elapsed_ms < 100, f"theme autosave took {elapsed_ms:.0f}ms"


# Offscreen-only painter noise from the opacity effect's source pixmap
# while the retheme lands at the dimmest point; the palette assertions
# below are the contract (also seen only under pytest-qt's capture).
@pytest.mark.qt_log_ignore(
    "QPainter::begin: A paint device can only be painted by one painter at a time",
    "QPainter::translate: Painter not active",
    "QPainter::worldTransform: Painter not active",
    "QPainter::setWorldTransform: Painter not active",
    "QWidgetEffectSourcePrivate::pixmap: Painter not active",
)
def test_rapid_toggle_back_during_fade_ends_on_requested_theme(qapp, tmp_path, monkeypatch):
    """A fade to the other theme must not repaint over a rapid toggle-back.

    The running dark fade's pending swap used to survive a light toggle
    issued during fade-out, leaving dark painted while config said light
    (dv-8rux). This pane uses the real _apply_theme (no stub).
    """
    import time

    from curation.config import Config
    from ui import theme as theme_mod
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_start_size_worker", lambda self: None)
    theme_mod.set_active_theme("light")
    theme_mod.apply_theme(qapp, "light", retheme=True)
    qapp.processEvents()
    cfg = Config()
    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = ""
    cfg.app.workspace = tmp_path
    cfg.app.theme_mode = "light"
    cfg.source_path = tmp_path / "config.json"
    pane = SettingsPane(cfg)
    pane.show()
    qapp.processEvents()
    try:
        # Start the dark fade; during fade-out the palette is still light.
        cfg.app.theme_mode = "dark"
        pane._apply_theme()
        qapp.processEvents()
        assert theme_mod.ACTIVE_THEME == "light"
        assert pane.window().graphicsEffect() is not None

        # Toggle straight back to light before the dimmest point.
        cfg.app.theme_mode = "light"
        pane._apply_theme()

        # Wait past where the old fade-out would have swapped (140 ms).
        deadline = time.perf_counter() + 0.45
        while time.perf_counter() < deadline:
            qapp.processEvents()
            time.sleep(0.005)
        assert cfg.app.theme_mode == "light"
        assert theme_mod.ACTIVE_THEME == "light", "stale dark swap repainted over the toggle-back"
        assert pane.window().graphicsEffect() is None

        # Same-theme dedupe still holds: a second dark request during the
        # fade-out does not retheme synchronously, and the fade completes.
        cfg.app.theme_mode = "dark"
        pane._apply_theme()
        qapp.processEvents()
        assert theme_mod.ACTIVE_THEME == "light"
        pane._apply_theme()
        qapp.processEvents()
        assert theme_mod.ACTIVE_THEME == "light", "same-theme fade was re-applied synchronously"
        deadline = time.perf_counter() + 1.0
        while time.perf_counter() < deadline and theme_mod.ACTIVE_THEME != "dark":
            qapp.processEvents()
            time.sleep(0.005)
        assert theme_mod.ACTIVE_THEME == "dark"
        # Let fade-in finish and the effect come off before teardown:
        # closing a window mid-fade trips offscreen painter warnings.
        deadline = time.perf_counter() + 1.0
        while time.perf_counter() < deadline and pane.window().graphicsEffect() is not None:
            qapp.processEvents()
            time.sleep(0.005)
    finally:
        pane.close()
        pane.deleteLater()
        theme_mod.set_active_theme("light")
        theme_mod.apply_theme(qapp, "light", retheme=True)
        qapp.processEvents()


def test_autosave_failure_keeps_the_edit_and_reports_inline(pane, monkeypatch):
    def boom(*_a, **_k):
        raise OSError("disk full")

    criticals = []
    monkeypatch.setattr(pane._config, "save", boom)
    monkeypatch.setattr("ui.settings_dialog.show_critical", lambda *a, **k: criticals.append(True))
    pane.token_edit.setText("a-token")
    pane._flush_autosave()
    pane._flush_autosave()  # a retry must not pop another modal
    assert criticals == [], "autosave IO failure must be status-line only"
    assert pane.has_unsaved_changes()
    assert "disk full" in pane._save_status.text()


@pytest.mark.parametrize("bad_url", ["ftp://example.org", "http://example.org", "httpx://x.test"])
def test_autosave_rejects_an_invalid_url_silently(pane, qapp, monkeypatch, bad_url):
    warnings = []
    monkeypatch.setattr(
        "ui.settings_dialog.show_warning",
        lambda *a, **k: warnings.append(True),
    )
    pane.url_edit.setText(bad_url)
    pane._flush_autosave()
    # Inline report only while typing; the dialog is for leaving.
    assert warnings == []
    assert pane._save_status.text()
    assert pane.has_unsaved_changes()


def test_confirm_leave_is_free_when_clean(pane, monkeypatch):
    assert pane.confirm_leave() is True


def test_confirm_leave_flushes_a_valid_edit(pane, monkeypatch):
    writes = []
    monkeypatch.setattr(pane._config, "save", lambda *a, **k: writes.append(1))
    pane.url_edit.setText("https://example.org")
    assert pane.confirm_leave() is True
    assert writes == [1]
    assert not pane.has_unsaved_changes()


def test_confirm_leave_blocks_an_invalid_url_with_the_dialog(pane, monkeypatch):
    warnings = []
    monkeypatch.setattr(
        "ui.settings_dialog.show_warning",
        lambda *a, **k: warnings.append(True),
    )
    pane.url_edit.setText("ftp://example.org")
    assert pane.confirm_leave() is False
    assert warnings == [True]
    assert pane.has_unsaved_changes()


def test_confirm_leave_save_failure_blocks_navigation(pane, monkeypatch):
    def boom(*_a, **_k):
        raise OSError("disk full")

    criticals = []
    monkeypatch.setattr(pane._config, "save", boom)
    monkeypatch.setattr("ui.settings_dialog.show_critical", lambda *a, **k: criticals.append(True))
    pane.token_edit.setText("a-token")
    assert pane.confirm_leave() is False
    assert criticals == [True], "the leave path keeps the failure dialog"
    assert pane.has_unsaved_changes()


# -- MainWindow guard (confirm_leave contract unchanged) ---------------------


def test_autosave_does_not_close_the_settings_pane(window, monkeypatch, tmp_path):
    """Autosave persist must not eject the curator from Settings (dv-nh8t)."""
    from ui.settings_dialog import SettingsPane

    win, pane = window
    pane._config.source_path = tmp_path / "config.json"
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    monkeypatch.setattr(win._dashboard, "reload", lambda: None)
    assert win._content_role() == "settings"

    pane.url_edit.setText("https://example.org")
    pane._flush_autosave()

    assert win._content_role() == "settings", "autosave closed the Settings pane"
    assert pane._config.dataverse.base_url == "https://example.org"


def test_theme_toggle_does_not_close_the_settings_pane(window, monkeypatch, tmp_path):
    """A theme toggle autosaves at once; the pane must stay put (dv-nh8t)."""
    from ui.settings_dialog import SettingsPane

    win, pane = window
    pane._config.source_path = tmp_path / "config.json"
    pane._config.app.theme_mode = "light"
    pane.reload()
    win._show_pane("settings")
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    monkeypatch.setattr(win._dashboard, "reload", lambda: None)

    pane.theme_toggle.setChecked(True)

    assert win._content_role() == "settings", "theme toggle closed the Settings pane"
    assert pane._config.app.theme_mode == "dark"


def test_settings_nav_toggle_still_closes_the_pane(window, monkeypatch, tmp_path):
    """The explicit close path (nav toggle off) still leaves Settings."""
    from ui.settings_dialog import SettingsPane

    win, pane = window
    pane._config.source_path = tmp_path / "config.json"
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    monkeypatch.setattr(win._dashboard, "reload", lambda: None)
    pane.url_edit.setText("https://example.org")
    pane._flush_autosave()
    assert win._content_role() == "settings"

    win._nav_settings.setChecked(False)

    assert win._content_role() == "dashboard"


def test_show_pane_cancel_keeps_settings(window, monkeypatch):
    win, pane = window
    pane.url_edit.setText("https://example.org")
    monkeypatch.setattr(pane, "confirm_leave", lambda parent=None: False)

    assert win._show_pane(None) is False
    assert win._content_role() == "settings"


def test_dashboard_cancel_keeps_settings(window, monkeypatch):
    win, pane = window
    pane.url_edit.setText("https://example.org")
    monkeypatch.setattr(pane, "confirm_leave", lambda parent=None: False)

    win._show_dashboard()
    assert win._content_role() == "settings"


def test_dashboard_discard_leaves_settings(window, monkeypatch):
    win, pane = window
    pane.url_edit.setText("https://example.org")
    monkeypatch.setattr(pane, "confirm_leave", lambda parent=None: True)

    win._show_dashboard()
    assert win._content_role() == "dashboard"


def test_open_dataset_cancel_does_not_replace_the_detail_view(window, monkeypatch):
    win, pane = window
    before = win._detail
    pane.url_edit.setText("https://example.org")
    monkeypatch.setattr(pane, "confirm_leave", lambda parent=None: False)

    win._open_dataset("doi:10.5072/FK2/GUARDED", "Guarded dataset")
    assert win._content_role() == "settings"
    assert win._detail is before


def test_review_config_cancel_keeps_settings(window, monkeypatch):
    win, pane = window
    pane.url_edit.setText("https://example.org")
    monkeypatch.setattr(pane, "confirm_leave", lambda parent=None: False)

    win._show_review_config()
    assert win._content_role() == "settings"


def test_window_close_cancel_is_ignored(window, monkeypatch):
    win, pane = window
    pane.url_edit.setText("https://example.org")
    monkeypatch.setattr(pane, "confirm_leave", lambda parent=None: False)

    event = QCloseEvent()
    win.closeEvent(event)
    assert not event.isAccepted()
