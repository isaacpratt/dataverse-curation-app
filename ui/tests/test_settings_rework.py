"""Settings rework (dv-9a40): presets, system theme, identity, libraries, badge.

Preset storage itself lives in curation/tests/test_user_presets.py; this
module covers the pane wiring and the nav badge.
"""

import json
import time
from pathlib import Path

import pytest


class _FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service, username) -> None:
        self.store.pop((service, username), None)


@pytest.fixture
def pane(qapp, tmp_path, monkeypatch):
    import curation.config as cfg_module
    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(cfg_module, "_keyring", _FakeKeyring())
    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    cfg = Config()
    cfg.app.workspace = tmp_path / "ws"
    cfg.app.workspace.mkdir(parents=True, exist_ok=True)
    cfg.source_path = Path(tmp_path) / "config.json"
    widget = SettingsPane(cfg)
    widget.resize(1100, 900)
    yield widget
    widget.close()
    widget.deleteLater()


def test_system_theme_round_trip(pane):
    """System stores "auto"; the segmented control maps it back to System."""
    pane._config.app.theme_mode = "auto"
    pane._apply_theme_buttons()
    assert pane._theme_buttons["system"].isChecked()
    assert not pane._theme_buttons["light"].isChecked()
    assert not pane._theme_buttons["dark"].isChecked()

    pane._theme_buttons["system"].setChecked(True)
    assert pane._config.app.theme_mode == "auto"
    # Snapshot for persist() stores "auto" as well.
    assert pane._snapshot()["theme_mode"] == "auto"

    pane._theme_buttons["dark"].setChecked(True)
    assert pane._config.app.theme_mode == "dark"
    pane._theme_buttons["light"].setChecked(True)
    assert pane._config.app.theme_mode == "light"


def test_system_theme_persists_as_auto(pane, qapp):
    pane._theme_buttons["system"].setChecked(True)
    pane._flush_autosave()
    saved = json.loads(Path(pane._config.source_path).read_text(encoding="utf-8"))
    assert saved["app"]["theme_mode"] == "auto"


def test_default_config_has_system_available(pane):
    for mode in ("light", "dark", "system"):
        assert mode in pane._theme_buttons


class _FakeClient:
    def __init__(self, base, token, **_kwargs):
        self.base = base
        self.token = token

    def get_me(self):
        return {
            "identifier": "curator1",
            "displayName": "Ada Curator",
            "superuser": True,
            "affiliation": "Example U",
        }

    def get_collection_roles(self, alias):
        return ["curator"]


class _FailingClient:
    def __init__(self, base, token, **_kwargs):
        pass

    def get_me(self):
        raise RuntimeError("boom")

    def get_collection_roles(self, alias):
        raise RuntimeError("boom")


def _spin(qapp, predicate, timeout: float = 10.0) -> bool:
    """Process Qt events until predicate holds or ``timeout`` seconds pass.

    The identity refresh runs on a worker thread and returns through a
    queued signal, so the wait must be measured in wall time: a fixed
    number of processEvents() loops finishes in a few milliseconds and
    loses the race on a loaded CI runner.
    """
    deadline = time.monotonic() + timeout
    while True:
        qapp.processEvents()
        if predicate():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.005)


def test_identity_refreshes_on_token_entry_success(pane, qapp, monkeypatch):
    monkeypatch.setattr("ui.settings_dialog.DataverseClient", _FakeClient)
    pane.url_edit.setText("https://example.org")
    pane.subtree_edit.setText("dv")
    pane.token_edit.setText("token-abc")
    assert _spin(qapp, lambda: pane._user_identifier.text() == "curator1")
    assert pane._user_display.text() == "Ada Curator"
    assert pane._user_role.text() == "curator"


def test_identity_refreshes_on_token_entry_failure(pane, qapp, monkeypatch):
    monkeypatch.setattr("ui.settings_dialog.DataverseClient", _FailingClient)
    pane.url_edit.setText("https://example.org")
    pane.subtree_edit.setText("dv")
    pane.token_edit.setText("token-abc")
    assert _spin(qapp, lambda: pane._user_identifier.text() == "No user returned")


def test_clearing_the_token_resets_identity(pane, qapp, monkeypatch):
    monkeypatch.setattr("ui.settings_dialog.DataverseClient", _FakeClient)
    pane.url_edit.setText("https://example.org")
    pane.token_edit.setText("token-abc")
    _spin(qapp, lambda: pane._user_identifier.text() == "curator1")
    pane.token_edit.clear()
    rows = [
        pane._user_identifier.text(),
        pane._user_display.text(),
        pane._user_affil.text(),
        pane._user_role.text(),
    ]
    assert rows == ["Not checked yet"] * 4


def test_frozen_libraries_view_is_read_only(qapp, tmp_path, monkeypatch):
    import sys

    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    cfg = Config()
    cfg.app.workspace = tmp_path
    cfg.app.tesseract = ""
    cfg.app.exiftool = ""
    widget = SettingsPane(cfg)
    try:
        assert widget._frozen_build is True
        assert widget._install_all_btn.isHidden()
        # Frozen builds drop the packages Action column entirely (no
        # "Bundled" caption and no install/uninstall buttons anywhere).
        from PySide6.QtWidgets import QPushButton

        assert widget.ext_table.columnCount() == 4
        for row in range(len(widget.EXTENSIONS)):
            # Column 4 no longer exists; a lookup is a null cell.
            cell = widget.ext_table.cellWidget(row, 4)
            assert cell is None or not cell.findChildren(QPushButton)
    finally:
        widget.close()
        widget.deleteLater()


def test_missing_libraries_show_install_actions(pane):
    # The probe is stubbed empty (nothing missing yet), so the button starts hidden.
    assert pane._install_all_btn.isHidden()
    # Pretend the probe found one missing package.
    pane._ext_probe_cache["h5py"] = (False, "", "Not Installed")
    pane._ext_probe_done = True
    pane._update_summary()
    assert not pane._install_all_btn.isHidden()


def test_packages_line_names_each_missing_item(pane):
    from ui.i18n import t

    # dv-winm: the packages line counts packages only (never tools), the
    # tools line reports the external binaries separately.
    pane._ext_probe_cache["h5py"] = (False, "", "Not Installed")
    pane._ext_probe_done = True
    pane._tool_resolved = {"tesseract": "", "exiftool": ""}
    pane._update_summary()
    total = len(pane.EXTENSIONS)
    expected = " ".join(
        [
            t(
                "settings.extensions.summary_available",
                available=total - 1,
                total=total,
            ),
            t(
                "settings.extensions.missing_item",
                name="h5py",
                consequence=t("settings.extensions.consequence_h5py"),
            ),
            t("settings.extensions.bundled_note"),
        ]
    )
    assert pane._packages_line.text() == expected
    assert pane._tools_line.text() == t(
        "settings.extensions.tools_available",
        installed=0,
        total=len(pane.TOOLS),
    )
    # Guidance is visible only while an external tool is missing.
    assert not pane._install_guidance.isHidden()


def test_packages_line_is_the_count_plus_bundled_note_when_all_available(pane):
    from ui.i18n import t

    pane._ext_probe_done = True
    pane._tool_resolved = {"tesseract": "tesseract", "exiftool": "exiftool"}
    pane._update_summary()
    total = len(pane.EXTENSIONS)
    expected = " ".join(
        [
            t(
                "settings.extensions.summary_available",
                available=total,
                total=total,
            ),
            t("settings.extensions.bundled_note"),
        ]
    )
    assert pane._packages_line.text() == expected
    assert pane._tools_line.text() == t(
        "settings.extensions.tools_available",
        installed=len(pane.TOOLS),
        total=len(pane.TOOLS),
    )
    # No tool is missing, so the install guidance stays hidden.
    assert pane._install_guidance.isHidden()


def test_stale_strings_are_gone():
    from ui.i18n import has, keys

    stale = [
        "about.diagnostics",
        "about.diag.version",
        "about.diag.api_token",
        "about.copy",
        "about.copy_tip",
        "settings.tabs.general",
        "settings.tabs.extensions",
        "settings.tabs.diagnostics",
        "settings.extensions.hint",
        "settings.extensions.reset_columns",
        "settings.extensions.reset_tip",
        "settings.extensions.refresh_tip",
        "help.release_notes",
        "help.release_notes_tip",
        "help.keyboard_shortcuts",
        "help.keyboard_shortcuts_tip",
        "about.release_notes",
        "settings.extensions.summary_all",
        "settings.extensions.summary_some",
        "settings.extensions.frozen_note",
        "settings.extensions.missing_tesseract",
        "settings.extensions.missing_exiftool",
        "settings.extensions.used_for_exiftool_missing",
        "about.updates.checked_just_now",
        "about.updates.never_checked",
        "about.updates.available",
        "about.updates.downloading",
        "about.updates.ready",
        "about.updates.check_failed_download",
        "about.updates.status_line",
        "about.updates.caption_never_checked",
        "about.updates.reason_network",
        "about.updates.reason_timeout",
        "about.updates.reason_rate_limited",
        "about.updates.reason_feed",
        "about.updates.reason_unknown",
    ]
    all_keys = set(keys())
    for key in stale:
        assert key not in all_keys, f"stale catalogue key still present: {key}"
    # And the replacements exist.
    for key in (
        "settings.tabs.connection",
        "settings.tabs.libraries",
        "settings.extensions.refresh_status",
        "settings.extensions.not_installed",
        "settings.extensions.consequence_h5py",
        "help.support_bundle",
        "help.bundle_version",
        "help.shortcuts_heading",
        "help.report_issue",
        "help.report_issue_tip",
        "about.updates.check_automatically",
        "about.source",
        "about.report_issue",
        "about.footer",
        "about.config_path",
        "about.workspace_path",
        "about.updates.checking",
        "about.updates.unavailable",
        "about.updates.failed",
        "about.updates.up_to_date",
        "log.copy",
        "settings.sections.identity",
        "settings.fields.config_file",
        "settings.connection.open_config",
        "settings.extensions.summary_available",
        "settings.extensions.missing_item",
        "settings.extensions.bundled_note",
        "settings.extensions.used_for_tesseract_missing",
        "about.updates.caption_last_checked",
    ):
        assert has(key), f"missing catalogue key: {key}"


def test_not_installed_label_is_title_case():
    from ui.i18n import t

    assert t("settings.extensions.not_installed") == "Not Installed"


def test_plain_http_is_rejected_for_base_url():
    from curation.config import normalise_base_url

    with pytest.raises(ValueError, match="plain HTTP"):
        normalise_base_url("http://example.org")


def test_nav_keys_and_aliases(pane):
    assert pane._nav_keys == ["connection", "libraries", "help", "about"]
    for legacy, current in [
        ("general", "connection"),
        ("extensions", "libraries"),
        ("diagnostics", "connection"),
    ]:
        assert pane._NAV_ALIASES[legacy] == current


def test_settings_gear_badge_set_clear_rebadge(win, monkeypatch):
    """Badge shows with a pending update, clears on About, re-arms on relaunch."""
    import ui.updater as updater

    monkeypatch.setattr(updater, "pending_version", lambda ws=None: "9.9.9")
    win._update_badge_cleared = False
    win._sync_update_badge()
    assert win._settings_badge.isVisibleTo(win._nav_settings)

    # Opening About clears it for the rest of the session.
    win._show_pane("about")
    assert not win._settings_badge.isVisibleTo(win._nav_settings)
    assert win._update_badge_cleared

    # A manual re-sync during the same session does not bring it back.
    win._sync_update_badge()
    assert not win._settings_badge.isVisibleTo(win._nav_settings)

    # A relaunch (fresh state) re-badges while the update is pending.
    win._update_badge_cleared = False
    win._sync_update_badge()
    assert win._settings_badge.isVisibleTo(win._nav_settings)

    # Tidy the shared session window: no update pending, badge hidden.
    monkeypatch.setattr(updater, "pending_version", lambda ws=None: None)
    win._update_badge_cleared = False
    win._sync_update_badge()
    assert not win._settings_badge.isVisibleTo(win._nav_settings)
    win._show_dashboard()


def test_gear_badge_hidden_when_nothing_pending(win, monkeypatch):
    import ui.updater as updater

    monkeypatch.setattr(updater, "pending_version", lambda ws=None: None)
    win._update_badge_cleared = False
    win._sync_update_badge()
    assert not win._settings_badge.isVisibleTo(win._nav_settings)
