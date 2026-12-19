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
    assert t("about.source") in texts
    assert t("about.report_issue") in texts
    assert t("help.support_bundle") in texts
    assert not hasattr(pane, "discarded")


def test_source_and_issue_buttons_wear_the_secondary_kind(win):
    """dv-p05t: "Format source" and "Report an issue" wear the secondary face.

    They are standard bordered, normal-height action buttons, not inline
    link text — the link face rendered them like uncertain text, and the
    About links should look like the actions they are.
    """
    from ui.theme import BUTTON_OBJECTS

    pane = _pane(win)
    by_text = {btn.text(): btn for btn in pane.findChildren(QPushButton)}
    for key in (t("about.source"), t("about.report_issue")):
        btn = by_text[key]
        assert btn.objectName() == BUTTON_OBJECTS["secondary"], (
            f"{key!r} is {btn.objectName()!r}, expected the secondary face"
        )


def test_about_shows_the_no_telemetry_footer(win):
    pane = _pane(win)
    labels = {lbl.text() for lbl in pane.findChildren(QLabel)}
    assert t("about.footer") in labels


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


def test_changelog_renders_a_prerelease_release(win):
    pane = _pane(win)
    pane._on_changelog_loaded(
        {
            "status": "fresh",
            "fetched_at": 1000,
            "releases": [
                {
                    "version": "v0.2.0-rc.2",
                    "title": "v0.2.0-rc.2",
                    "published": "2026-12-14",
                    "body": "Release candidate with the response composer.",
                    "url": RELEASES_URL,
                },
                {
                    "version": "v0.2.0-rc.1",
                    "title": "v0.2.0-rc.1",
                    "published": "2026-11-17",
                    "body": "First release candidate.",
                    "url": RELEASES_URL,
                },
            ],
        }
    )
    shown = pane._changelog.toPlainText()
    assert "v0.2.0-rc.2" in shown
    assert "2026-12-14" in shown
    assert "response composer" in shown
    assert "v0.2.0-rc.1" in shown
    assert "2026-11-17" in shown
    assert shown.index("v0.2.0-rc.2") < shown.index("v0.2.0-rc.1")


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


# ------------------------------------------------------------------
# Updates section: a stubbed updater, no feed, no velopack
# ------------------------------------------------------------------


def _pane_with_updater(monkeypatch: Any, *, pending: str | None, last: int | None) -> Any:
    """Build an AboutPane whose update state comes from stubbed prefs."""
    import ui.updater as updater
    from ui.about_pane import AboutPane

    monkeypatch.setattr(updater, "pending_version", lambda ws=None: pending)
    monkeypatch.setattr(updater, "last_checked_at", lambda ws=None: last)
    pane = AboutPane()
    pane.show()
    return pane


def test_version_label_shows_the_installed_version(qapp, monkeypatch):
    from engine import __version__

    pane = _pane_with_updater(monkeypatch, pending=None, last=None)
    titles = [lbl.text() for lbl in pane.findChildren(QLabel) if lbl.objectName() == "HeadlineMD"]
    assert titles
    assert f"v{__version__}" in " ".join(titles)
    pane.close()
    pane.deleteLater()


def test_the_check_button_is_present(qapp, monkeypatch):
    pane = _pane_with_updater(monkeypatch, pending=None, last=None)
    texts = {btn.text() for btn in pane.findChildren(QPushButton) if btn.isVisibleTo(pane)}
    assert t("about.updates.check_now") in texts
    pane.close()
    pane.deleteLater()


def test_updates_section_has_one_status_line(qapp, monkeypatch):
    pane = _pane_with_updater(monkeypatch, pending=None, last=None)
    assert not hasattr(pane, "_update_status")
    assert pane._update_last_checked.text() == t("about.updates.caption_last_checked", when="never")
    pane.close()
    pane.deleteLater()


def test_up_to_date_state_when_the_feed_has_been_checked(qapp, monkeypatch):
    import time as _time

    pane = _pane_with_updater(monkeypatch, pending=None, last=1_764_000_000)
    when = _time.strftime("%Y-%m-%d %H:%M", _time.localtime(1_764_000_000))
    assert pane._update_last_checked.text() == t("about.updates.caption_last_checked", when=when)
    assert pane._update_button.text() == t("about.updates.check_now")
    pane.close()
    pane.deleteLater()


def test_update_ready_state_offers_restart(qapp, monkeypatch):
    pane = _pane_with_updater(monkeypatch, pending="9.9.9", last=1_764_000_000)
    assert pane._update_button.text() == t("about.updates.restart_now", version="9.9.9")
    pane.close()
    pane.deleteLater()


def test_check_automatically_toggle_writes_the_pref(qapp, monkeypatch):
    import ui.updater as updater
    from ui.about_pane import AboutPane

    writes: list[bool] = []
    monkeypatch.setattr(updater, "auto_check_enabled", lambda ws=None: True)
    monkeypatch.setattr(updater, "set_auto_check_enabled", lambda v, ws=None: writes.append(v))
    pane = AboutPane()
    assert pane._auto_check.isChecked() is True
    pane._auto_check.setChecked(False)
    assert writes == [False]
    pane._auto_check.setChecked(True)
    assert writes == [False, True]
    pane.close()
    pane.deleteLater()


def test_a_check_inside_the_cooldown_is_reported_calmly(qapp, monkeypatch):
    pane = _pane_with_updater(monkeypatch, pending=None, last=1_764_000_000)
    pane._on_check_finished({"status": "cooldown"})
    assert pane._update_state == "cooldown"
    assert pane._update_button.text() == t("about.updates.check_now")
    pane.close()
    pane.deleteLater()


def test_the_one_line_notice_and_paths_render(qapp, monkeypatch):
    """The MIT/no-telemetry line and the path lines sit under the title.

    The workspace line is hidden when no workspace is configured; the config
    line always renders (dv-fu4m layout).
    """
    from ui import about_pane

    monkeypatch.setattr(about_pane, "_config_path_text", lambda: "~/app/config.json")
    monkeypatch.setattr(about_pane, "_workspace_path_text", lambda: "~/Data/workspace")
    pane = about_pane.AboutPane()
    pane.show()
    qapp.processEvents()
    labels = [lbl.text() for lbl in pane.findChildren(QLabel) if lbl.text()]
    assert t("about.footer") in labels
    assert t("about.config_path", config="~/app/config.json") in labels
    assert t("about.workspace_path", workspace="~/Data/workspace") in labels
    assert pane._workspace_line.isVisibleTo(pane)
    pane.close()
    pane.deleteLater()


def test_the_workspace_line_hides_when_no_workspace_is_set(qapp, monkeypatch):
    from ui import about_pane

    monkeypatch.setattr(about_pane, "_config_path_text", lambda: "~/app/config.json")
    monkeypatch.setattr(about_pane, "_workspace_path_text", lambda: "")
    pane = about_pane.AboutPane()
    pane.show()
    qapp.processEvents()
    assert not pane._workspace_line.isVisibleTo(pane)
    pane.close()
    pane.deleteLater()


def test_the_whats_new_row_holds_the_changelog_and_link_buttons(qapp, monkeypatch):
    pane = _pane_with_updater(monkeypatch, pending=None, last=None)
    texts = {btn.text() for btn in pane.findChildren(QPushButton)}
    assert t("about.changelog.all_releases") in texts  # the "Changelog" link
    assert t("about.source") in texts
    assert t("about.report_issue") in texts
    pane.close()
    pane.deleteLater()


def test_a_check_in_flight_keeps_the_button_visible_and_disabled(qapp, monkeypatch):
    """dv-fu4m: the button never disappears while a check runs."""
    pane = _pane_with_updater(monkeypatch, pending=None, last=None)
    pane._update_state = "checking"
    pane._refresh_update_ui()
    assert pane._update_button.isVisibleTo(pane)
    assert not pane._update_button.isEnabled()
    assert pane._update_button.text() == t("about.updates.checking")
    assert pane._update_last_checked.text() == t("about.updates.checking")
    pane.close()
    pane.deleteLater()


def test_an_unavailable_check_keeps_the_button_and_says_so(qapp, monkeypatch):
    pane = _pane_with_updater(monkeypatch, pending=None, last=None)
    pane._on_check_finished({"status": "unavailable"})
    assert pane._update_state == "unavailable"
    assert pane._update_button.isVisibleTo(pane)
    assert pane._update_button.isEnabled()
    assert pane._update_button.text() == t("about.updates.check_now")
    assert pane._update_last_checked.text() == t("about.updates.unavailable")
    pane.close()
    pane.deleteLater()


def test_a_failed_check_keeps_the_button_and_says_so(qapp, monkeypatch):
    pane = _pane_with_updater(monkeypatch, pending=None, last=None)
    pane._on_check_finished({"status": "failed"})
    assert pane._update_state == "failed"
    assert pane._update_button.isVisibleTo(pane)
    assert pane._update_button.isEnabled()
    assert pane._update_button.text() == t("about.updates.check_now")
    assert pane._update_last_checked.text() == t("about.updates.failed")
    pane.close()
    pane.deleteLater()


def test_an_up_to_date_check_folds_into_the_status_line(qapp, monkeypatch):
    """dv-fu4m: "Up to date" reads beside the last-checked fact, one line."""
    import time as _time

    pane = _pane_with_updater(monkeypatch, pending=None, last=1_764_000_000)
    pane._on_check_finished({"status": "up_to_date"})
    assert pane._update_state == "up_to_date"
    when = _time.strftime("%Y-%m-%d %H:%M", _time.localtime(1_764_000_000))
    assert (
        pane._update_last_checked.text()
        == f"{t('about.updates.up_to_date')} · {t('about.updates.caption_last_checked', when=when)}"
    )
    assert pane._update_button.isVisibleTo(pane)
    assert pane._update_button.isEnabled()
    assert pane._update_button.text() == t("about.updates.check_now")
    pane.close()
    pane.deleteLater()
