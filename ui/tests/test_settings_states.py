"""P2 named states for Settings identity + collection role (checked= branches).

Promoted from probe33/34_p2_states*.py — every row reads a named state
("Not checked yet" / "No user returned" / "Couldn't check" / "No direct
role"), never a bare dash, and checked=False never implies a failed check.
All three renderers are pure local code; the network path in
_refresh_user_info only runs when URL *and* token are set, so the
empty-token refresh below is synchronous and offline.
"""

from typing import Any

DASH = "\u2014"


def _identity_rows(pane: Any):
    return [
        pane._user_identifier.text(),
        pane._user_display.text(),
        pane._user_affil.text(),
        pane._user_role.text(),
    ]


def test_initial_rows_are_named(win):
    rows = _identity_rows(win._ensure_settings())
    assert all(t and t != DASH for t in rows), rows


def test_identity_value_takes_the_form_field_width(qapp, tmp_path, monkeypatch):
    """A long affiliation must not wrap inside the "Checking…" width.

    Identity values are Preferred labels in a QFormLayout whose
    ExpandingFieldsGrow policy leaves non-expanding fields at their size
    hint: once the user check resolved, "McMaster University" wrapped in a
    71px column while the row kept its one-line height and clipped the
    second line. The value now expands to the field column (probe_text_fit).
    """
    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    cfg = Config()
    cfg.app.workspace = tmp_path
    pane = SettingsPane(cfg)
    try:
        pane.resize(960, 800)
        pane.show()
        for _ in range(6):
            qapp.processEvents()
        label = pane._user_affil
        label.setText("McMaster University")
        for _ in range(6):
            qapp.processEvents()
        assert label.width() >= 200, label.geometry()
        assert label.height() >= label.heightForWidth(label.width())
    finally:
        pane.close()
        pane.deleteLater()


def test_theme_controls_live_on_the_connection_tab(win):
    """Light/Dark/System segmented control on Connection, no dropdown."""
    from PySide6.QtWidgets import QPushButton, QTabWidget

    pane = win._ensure_settings()
    tab_widgets = pane.findChildren(QTabWidget)
    assert tab_widgets, "settings has a tab widget"
    labels = [tab_widgets[0].tabText(i) for i in range(tab_widgets[0].count())]
    assert "Appearance" not in labels, labels
    connection_index = labels.index("Connection")
    connection_page = tab_widgets[0].widget(connection_index)
    for mode in ("light", "dark", "system"):
        assert pane._theme_buttons[mode] in connection_page.findChildren(QPushButton)
    assert not hasattr(pane, "theme_mode_combo")
    assert not hasattr(pane, "auto_theme_checkbox")


def test_checked_but_empty_reads_no_user_returned(win):
    pane = win._ensure_settings()
    pane._set_user_info(
        None, "Could not verify identity - check the URL/token (see log).", checked=True
    )
    rows = _identity_rows(pane)
    # Only the three profile-value rows are _set_user_info's; the role row
    # is a separate renderer (_set_collection_role), so it is not asserted.
    assert rows[:3] == ["No user returned"] * 3, rows


def test_unchecked_reads_not_checked_yet(win):
    pane = win._ensure_settings()
    pane._set_user_info(None, "", checked=False)
    rows = _identity_rows(pane)
    assert rows[:3] == ["Not checked yet"] * 3, rows


def test_profile_payload_renders_fields(win):
    pane = win._ensure_settings()
    pane._set_user_info(
        {
            "identifier": "curator1",
            "displayName": "Ada Curator",
            "superuser": True,
            "affiliation": "Example U",
        },
        "Connected.",
        checked=True,
    )
    assert pane._user_identifier.text() == "curator1"
    assert pane._user_display.text() == "Ada Curator"
    assert pane._user_affil.text() == "Example U"
    assert pane._user_status.text() == "Connected."


def test_absent_profile_fields_read_not_set(win):
    pane = win._ensure_settings()
    pane._set_user_info({"identifier": "curator1"}, "", checked=True)
    assert pane._user_identifier.text() == "curator1"
    assert pane._user_display.text() == "Not set"
    assert pane._user_affil.text() == "Not set"


def test_role_checked_failure_reads_couldnt_check(win):
    pane = win._ensure_settings()
    pane._set_collection_role(None, "mcmaster", checked=True)
    assert pane._user_role.text() == "Couldn't check"


def test_role_checked_empty_list_reads_no_direct_role(win):
    pane = win._ensure_settings()
    pane._set_collection_role([], "mcmaster", checked=True)
    assert pane._user_role.text() == "No direct role"


def test_role_checked_without_alias_reads_not_checked(win):
    pane = win._ensure_settings()
    pane._set_collection_role(None, "", checked=True)
    assert pane._user_role.text() == "Not checked yet"


def test_role_unchecked_keeps_named_state(win):
    pane = win._ensure_settings()
    pane._set_collection_role(None, "mcmaster", checked=False)
    assert pane._user_role.text() == "Not checked yet"


def test_empty_token_refresh_stays_offline_and_named(win):
    pane = win._ensure_settings()
    saved = pane.token_edit.text()
    pane.token_edit.clear()
    try:
        pane._refresh_user_info()  # short-circuits locally: no token
        rows = _identity_rows(pane)
        assert rows == ["Not checked yet"] * 4, rows
    finally:
        pane.token_edit.setText(saved)


# -- settings page restructure (dv-mqts, dv-p2jr, dv-cjf2) --------------------


def test_settings_has_a_vertical_navigation_with_five_entries(qapp, tmp_path, monkeypatch):
    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    cfg = Config()
    cfg.app.workspace = tmp_path
    pane = SettingsPane(cfg)
    try:
        labels = [pane._nav.item(i).text() for i in range(pane._nav.count())]
        assert labels == [
            "Connection",
            "Libraries",
            "Help",
            "About",
        ], labels
        # The tab bar is hidden: the list is the one tab strip.
        assert not pane._tabs.tabBar().isVisible()
        # Selecting an entry swaps the page.
        pane.select_page("diagnostics")  # legacy alias → connection
        assert pane._tabs.currentWidget() is pane._tabs.widget(0)
        pane.select_page("general")  # legacy alias → connection
        assert pane._tabs.currentWidget() is pane._tabs.widget(0)
        pane.select_page("about")
        assert pane._tabs.currentWidget() is pane._about_page
    finally:
        pane.close()
        pane.deleteLater()


def test_settings_card_header_wears_the_shared_pale(qapp, tmp_path, monkeypatch):
    """The header is the kit-default pale band, not a raw hex (dv-p2jr, dv-gs3c)."""
    from PySide6.QtWidgets import QFrame

    from curation.config import Config
    from ui.settings_dialog import SettingsPane
    from ui.theme import role

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    cfg = Config()
    cfg.app.workspace = tmp_path
    pane = SettingsPane(cfg)
    try:
        top = pane._card.findChild(QFrame, "CardTopBar")
        assert top is not None
        # The sheet is the kit default, so it carries the pale page role.
        assert role("SURFACE_PAGE") in top.styleSheet()
    finally:
        pane.close()
        pane.deleteLater()


def test_identity_rows_live_on_the_connection_page(qapp, tmp_path, monkeypatch):
    """The signed-in user block moved under Check connection (dv-9a40)."""
    from PySide6.QtWidgets import QWidget

    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    cfg = Config()
    cfg.app.workspace = tmp_path
    pane = SettingsPane(cfg)
    try:
        connection_page = pane._tabs.widget(0)
        # The block sits in a rounded Identity frame inside the tab's
        # scroll area now (dv-zif3); assert the ancestry, not the immediate
        # parent, so the rows still count as living on the page.
        ancestor: QWidget | None = pane._user_affil
        while ancestor is not None and ancestor is not connection_page:
            ancestor = ancestor.parentWidget()
        assert ancestor is connection_page
        # The environment dump is gone; Diagnostics no longer exists.
        assert not hasattr(pane, "_diag_page")
        assert not hasattr(pane, "_diag_text")
    finally:
        pane.close()
        pane.deleteLater()


def test_help_and_about_are_not_top_level_pages(win):
    """They are Settings entries now (dv-mqts)."""
    win._show_about()
    assert win._stack.currentWidget() is win._settings_page
    assert win._settings._tabs.currentWidget() is win._settings._about_page
    win._show_help()
    assert win._stack.currentWidget() is win._settings_page
    assert win._settings._tabs.currentWidget() is win._settings._help_page
    assert win._nav_help is None
    assert win._nav_help_index is None
