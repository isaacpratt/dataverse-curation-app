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

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self: None)
    # Entering a token schedules an identity refresh against the real
    # instance; these tests are about autosave, not identity (dv-vroq).
    monkeypatch.setattr(SettingsPane, "_refresh_user_info", lambda self: None)
    # Theme application repaints every live widget; these tests are about
    # persistence, not painting.
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    cfg = Config()
    cfg.source_path = tmp_path / "config.json"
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


def test_debounce_timer_fires_and_writes_to_disk(pane, qtbot, tmp_path, monkeypatch):
    """Letting the 400 ms timer fire persists with no explicit flush (dv-l8wf)."""
    import json

    import curation.config as cfg_module

    class FakeKeyring:
        def get_password(self, service: str, username: str) -> str | None:
            return None

        def set_password(self, service: str, username: str, password: str) -> None:
            pass

        def delete_password(self, service: str, username: str) -> None:
            pass

    monkeypatch.setattr(cfg_module, "_keyring", FakeKeyring())
    path = tmp_path / "config.json"
    pane._config.source_path = path
    pane.url_edit.setText("https://example.org")
    assert not path.exists()

    # Condition-based wait (not a fixed qWait): under -n 4 load a fixed
    # 600 ms slice can starve the timer; waitUntil polls with events.
    qtbot.waitUntil(lambda: path.exists(), timeout=5000)

    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["dataverse"]["base_url"] == "https://example.org"
    assert not pane.has_unsaved_changes()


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

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    monkeypatch.setattr(SettingsPane, "_refresh_user_info", lambda self: None)
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    cfg = Config()
    cfg.source_path = tmp_path / "config.json"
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


def test_save_url_as_preset_names_the_window_apart_from_the_field(pane, monkeypatch):
    """The preset-name prompt separates window title from field label (dv-4unc)."""
    from ui.i18n import t

    calls: list[tuple[tuple[object, ...], dict[str, object]]] = []

    def _prompt(*_args: object, **_kwargs: object) -> str:
        calls.append((_args, _kwargs))
        return "Backup"

    monkeypatch.setattr("ui.settings_dialog.ask_text", _prompt)
    monkeypatch.setattr("ui.settings_dialog.save_user_preset", lambda *_a, **_k: None)
    pane.url_edit.setText("https://example.org/base")
    pane._save_url_as_preset()
    assert calls, "the save-as-preset flow must prompt for a name"
    (_parent, title, label), _kwargs = calls[-1]
    assert title == t("settings.presets.name_title")
    assert label == t("settings.presets.name_prompt")
    assert title != label, "the prompt title must not repeat the field label"


def test_theme_toggle_persists_immediately_and_survives_readback(pane, qapp, tmp_path):
    from curation.config import Config

    path = tmp_path / "config.json"
    pane._config.source_path = path
    pane._theme_buttons["dark"].setChecked(True)
    _flush(pane, qapp)
    assert pane._config.app.theme_mode == "dark"
    reloaded = Config.load(path)
    assert reloaded.app.theme_mode == "dark"
    pane._theme_buttons["light"].setChecked(True)
    _flush(pane, qapp)
    assert Config.load(path).app.theme_mode == "light"


# Same offscreen effect-source painter noise as the fade test below: this
# pane uses the real _apply_theme, so its fade retheme lands under capture.
@pytest.mark.qt_log_ignore(
    "QPainter::begin: A paint device can only be painted by one painter at a time",
    "QPainter::translate: Painter not active",
    "QPainter::worldTransform: Painter not active",
    "QPainter::setWorldTransform: Painter not active",
    "QWidgetEffectSourcePrivate::pixmap: Painter not active",
)
def test_theme_only_save_skips_the_credential_store(qapp, tmp_path, monkeypatch):
    """Real Config.save fast path: no keyring/ACL work (dv-l8wf).

    Only the credential-store/ACL boundary is stubbed (a counting keyring
    that sleeps 2 s if written, a counting subprocess.run); Config.save and
    _apply_theme are real. The generous upper bound stays well below the
    stubbed keyring delay so a regressed full save still fails, without
    turning a loaded runner's 200 ms save into a flake (dv-vroq).
    """
    import json
    import subprocess

    import curation.config as cfg_module
    from curation.config import Config
    from ui import theme as theme_mod
    from ui.settings_dialog import SettingsPane

    class CountingKeyring:
        def __init__(self) -> None:
            self.store: dict[tuple[str, str], str] = {}
            self.set_calls = 0
            self.delay = 0.0

        def get_password(self, service: str, username: str) -> str | None:
            return self.store.get((service, username))

        def set_password(self, service: str, username: str, password: str) -> None:
            self.set_calls += 1
            if self.delay:
                time.sleep(self.delay)
            self.store[(service, username)] = password

        def delete_password(self, service: str, username: str) -> None:
            self.store.pop((service, username), None)

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self: None)
    keyring = CountingKeyring()
    monkeypatch.setattr(cfg_module, "_keyring", keyring)
    theme_mod.set_active_theme("light")
    theme_mod.apply_theme(qapp, "light", retheme=True)
    qapp.processEvents()

    path = tmp_path / "config.json"
    cfg = Config()
    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = "tok"
    cfg.app.workspace = tmp_path
    cfg.app.theme_mode = "light"
    cfg.source_path = path
    cfg.save(path)  # baseline: token now keyring-backed
    assert cfg.dataverse.api_token_source == "keyring"

    pane = SettingsPane(cfg)
    pane.show()
    qapp.processEvents()
    try:
        acl_calls: list[Any] = []
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: acl_calls.append(a))
        keyring.set_calls = 0
        keyring.delay = 2.0  # a regressed full save blows the timing budget

        start = time.perf_counter()
        pane._theme_buttons["dark"].setChecked(True)
        elapsed_ms = (time.perf_counter() - start) * 1000

        assert keyring.set_calls == 0, "theme-only save touched the credential store"
        assert acl_calls == [], "theme-only save ran the ACL subprocess"
        assert elapsed_ms < 1500, f"theme autosave took {elapsed_ms:.0f}ms"
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert raw["app"]["theme_mode"] == "dark"
        assert raw["dataverse"]["api_token"] == ""
        assert raw["dataverse"]["api_token_source"] == "keyring"

        def _settle() -> None:
            deadline = time.perf_counter() + 1.5
            while time.perf_counter() < deadline and pane.window().graphicsEffect() is not None:
                qapp.processEvents()
                time.sleep(0.005)

        _settle()
        assert theme_mod.ACTIVE_THEME == "dark"
        pane._theme_buttons["light"].setChecked(True)  # restore light (and its fade)
        _settle()
        assert theme_mod.ACTIVE_THEME == "light"
    finally:
        pane.close()
        pane.deleteLater()
        theme_mod.set_active_theme("light")
        theme_mod.apply_theme(qapp, "light", retheme=True)
        qapp.processEvents()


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

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self: None)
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
        # Assert synchronously: processEvents() here can run long enough on a
        # loaded runner to finish the 140 ms fade and swap dark before the
        # toggle-back below (dv-vroq).
        cfg.app.theme_mode = "dark"
        pane._apply_theme()
        assert theme_mod.ACTIVE_THEME == "light"
        assert pane.window().graphicsEffect() is not None

        # Toggle straight back to light before the dimmest point.
        cfg.app.theme_mode = "light"
        pane._apply_theme()

        # Wait for the superseded fade to run its full course (fade-out
        # swap attempt + fade-in + effect removal): effect-gone proves
        # the stale swap was attempted and did not repaint dark.
        # Condition-based, not a fixed sleep, so loaded xdist workers pass.
        deadline = time.perf_counter() + 2.5
        while time.perf_counter() < deadline and pane.window().graphicsEffect() is not None:
            qapp.processEvents()
            time.sleep(0.005)
        assert cfg.app.theme_mode == "light"
        assert theme_mod.ACTIVE_THEME == "light", "stale dark swap repainted over the toggle-back"
        assert pane.window().graphicsEffect() is None

        # Same-theme dedupe still holds: a second dark request during the
        # fade-out does not retheme synchronously, and the fade completes.
        cfg.app.theme_mode = "dark"
        pane._apply_theme()
        assert theme_mod.ACTIVE_THEME == "light"
        pane._apply_theme()
        assert theme_mod.ACTIVE_THEME == "light", "same-theme fade was re-applied synchronously"
        deadline = time.perf_counter() + 2.5
        while time.perf_counter() < deadline and theme_mod.ACTIVE_THEME != "dark":
            qapp.processEvents()
            time.sleep(0.005)
        assert theme_mod.ACTIVE_THEME == "dark"
        # Let fade-in finish and the effect come off before teardown:
        # closing a window mid-fade trips offscreen painter warnings.
        deadline = time.perf_counter() + 2.5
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

    pane._theme_buttons["dark"].setChecked(True)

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
