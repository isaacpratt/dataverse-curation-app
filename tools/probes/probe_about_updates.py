"""Probe: the About pane shows the Updates section and stays inside 960 px.

The updater is stubbed at the module boundary (no network, no velopack
import): one pass with the feed up-to-date, one pass with an update
already downloaded and pending a restart, one pass with a changelog
outcome carrying a prerelease release (heading, date, body) instead of
the empty state, and one pass over the support actions (Source / Report
an issue / Copy support bundle / the Check automatically toggle) including
a click that copies the bundle and a token-leak check. Every pass must
find the same card, the same one button, and nothing that clips at 960 px
wide. The scene is captured to PNG for the release notes.

Run: python tools/probes/probe_about_updates.py
"""

from __future__ import annotations

import sys
import time

from _common import Report, boot, save_artifact


def _find_button_by_text(pane, text: str):
    from PySide6.QtWidgets import QPushButton

    return [b for b in pane.findChildren(QPushButton) if b.text() == text]


def _visible_labels(pane):
    from PySide6.QtWidgets import QLabel

    return [lbl.text() for lbl in pane.findChildren(QLabel) if lbl.text()]


def _right_most_edge(pane) -> float:
    """Right edge of every visible widget inside the pane (px)."""
    from PySide6.QtWidgets import QWidget

    edges = [
        (w.geometry().x() + w.width()) for w in pane.findChildren(QWidget) if w.isVisibleTo(pane)
    ]
    return max(edges, default=0.0)


def _seed_pending_pref(pane, cfg, version: str) -> None:
    from pathlib import Path

    from curation.storage import write_ui_pref

    write_ui_pref(Path(cfg.app.workspace), "update_pending_version", version)
    write_ui_pref(Path(cfg.app.workspace), "update_check_last", int(time.time()))


def _pass_unavailable_check(app, cfg, report) -> None:
    """Keep the Check for updates button through an unavailable check.

    A real click must not make the button vanish (dv-fu4m: it used to
    disappear on the checking/unavailable path, leaving no way to retry).
    The stubbed manager resolves to None, so the forced check reports
    "unavailable" before any network or cooldown logic. The pending version
    seeded by pass 2 lives in the same throwaway workspace, so clear it first
    or this pane would open in the "ready" state.
    """
    from pathlib import Path

    from PySide6.QtWidgets import QPushButton

    import ui.about_pane as about_pane
    from curation.storage import write_ui_pref
    from ui.about_pane import AboutPane
    from ui.i18n import t

    # Pin the path labels so the Config/Workspace lines render the same on
    # every machine (the real config.json may not carry a workspace).
    about_pane._config_path_text = lambda: "~/app/config.json"
    about_pane._workspace_path_text = lambda: "~/Data/workspace"

    write_ui_pref(Path(cfg.app.workspace), "update_pending_version", None)
    pane5 = AboutPane()
    pane5.resize(960, pane5.sizeHint().height() or 700)
    pane5.show()
    for _ in range(10):
        app.processEvents()

    check_btn = next(
        b for b in pane5.findChildren(QPushButton) if b.text() == t("about.updates.check_now")
    )
    check_btn.click()
    # The check runs on a worker thread; pump until the outcome lands.
    for _ in range(200):
        app.processEvents()
        if pane5._update_state != "checking":
            break
        time.sleep(0.01)
    if pane5._update_state == "checking":
        worker = pane5._check_worker
        if worker is not None:
            worker.wait(5000)
        for _ in range(10):
            app.processEvents()

    labels5 = " ".join(_visible_labels(pane5))
    report.check(pane5._update_state == "unavailable", "a manual check ends unavailable")
    report.check(
        bool(_find_button_by_text(pane5, t("about.updates.check_now"))),
        "the Check for updates button survives an unavailable check",
    )
    report.check(
        t("about.updates.unavailable") in labels5,
        "the unavailable message replaces the status line",
    )
    report.check(
        t("about.footer") in labels5, "the MIT/no-telemetry notice renders after the check"
    )
    report.check("Config:" in labels5, "the config path line renders after the check")
    report.check("Workspace:" in labels5, "the workspace path line renders after the check")
    whats_new_btns = [b.text() for b in pane5.findChildren(QPushButton)]
    for label in (
        t("about.changelog.all_releases"),
        t("about.source"),
        t("about.report_issue"),
    ):
        report.check(label in whats_new_btns, f"the {label!r} button sits in the What's new row")
    edge5 = _right_most_edge(pane5)
    report.check(
        edge5 <= 960,
        "nothing clipped at 960 px wide (unavailable)",
        f"rightmost {edge5:.0f} px",
    )
    save_artifact(pane5, "about-updates-unavailable.png")
    pane5.close()


def main() -> int:
    app, cfg = boot()
    report = Report("about pane: updates section")

    from pathlib import Path

    import ui.updater as updater
    from ui.about_pane import AboutPane

    # The pane asks the update module for UI prefs; point every read/write at
    # the throwaway workspace (never the user's ui_prefs.json).
    updater._resolve_workspace = lambda ws: Path(cfg.app.workspace)

    # No feed reachable, nothing pending, but the check clock is fresh:
    # the pane shows the up-to-date state with the action button.
    updater.make_update_manager = lambda: None
    # The changelog has its own GitHub feed; this probe is about updates.
    AboutPane._start_changelog_load = lambda self, **kwargs: None
    pane = AboutPane()
    pane.resize(960, pane.sizeHint().height() or 700)
    pane.show()
    for _ in range(10):
        app.processEvents()

    report.check("Updates" in " ".join(_visible_labels(pane)), "the Updates heading renders")
    report.check(
        bool(_find_button_by_text(pane, "Check for updates")),
        "the Check for updates button is present",
    )
    report.check(
        not _find_button_by_text(pane, "Restart and install v0.2.0"),
        "the restart action is hidden before an install is downloaded",
    )
    edge = _right_most_edge(pane)
    report.check(edge <= 960, "nothing clipped at 960 px wide", f"rightmost {edge:.0f} px")

    save_artifact(pane, "about-updates-fresh.png")

    # Second pass: an update is already downloaded and pending a restart.
    _seed_pending_pref(pane, cfg, "0.2.0")
    pane2 = AboutPane()
    pane2.resize(960, pane2.sizeHint().height() or 700)
    pane2.show()
    for _ in range(10):
        app.processEvents()

    labels = " ".join(_visible_labels(pane2))
    report.check("0.2.0" in labels, "the pending version is shown")
    report.check(
        bool(_find_button_by_text(pane2, "Restart and install v0.2.0")),
        "the Restart and install action appears",
    )
    edge2 = _right_most_edge(pane2)
    report.check(
        edge2 <= 960, "nothing clipped at 960 px wide (pending state)", f"rightmost {edge2:.0f} px"
    )

    save_artifact(pane2, "about-updates-pending.png")
    pane.close()
    pane2.close()

    # Third pass: the changelog renders a prerelease release (with body)
    # instead of the empty-state string, at the same 960 px width.
    pane3 = AboutPane()
    pane3._on_changelog_loaded(
        {
            "status": "fresh",
            "fetched_at": int(time.time()),
            "releases": [
                {
                    "version": "v0.2.0-rc.2",
                    "title": "v0.2.0-rc.2",
                    "published": "2026-12-14",
                    "body": "Release candidate with the response composer.",
                    "url": "https://github.com/isaacpratt/dataverse-curation-app/releases",
                },
                {
                    "version": "v0.2.0-rc.1",
                    "title": "v0.2.0-rc.1",
                    "published": "2026-11-17",
                    "body": "First release candidate.",
                    "url": "https://github.com/isaacpratt/dataverse-curation-app/releases",
                },
            ],
        }
    )
    pane3.resize(960, pane3.sizeHint().height() or 700)
    pane3.show()
    for _ in range(10):
        app.processEvents()

    changelog_text = pane3._changelog.toPlainText()
    report.check("v0.2.0-rc.2" in changelog_text, "the prerelease heading renders")
    report.check("2026-12-14" in changelog_text, "the prerelease date renders")
    report.check(
        "Release candidate with the response composer." in changelog_text,
        "the prerelease body renders",
    )
    report.check(
        "No releases have been published yet." not in changelog_text,
        "the empty-state string is not shown while prereleases exist",
    )
    edge3 = _right_most_edge(pane3)
    report.check(
        edge3 <= 960, "nothing clipped at 960 px wide (changelog)", f"rightmost {edge3:.0f} px"
    )

    save_artifact(pane3, "about-updates-changelog.png")
    pane3.close()

    # Fourth pass: the support actions live on the About card and the
    # bundle they copy is rebuilt live and carries no token.
    pane4 = AboutPane()
    pane4.resize(960, pane4.sizeHint().height() or 700)
    pane4.show()
    for _ in range(10):
        app.processEvents()

    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QPushButton

    buttons = [b.text() for b in pane4.findChildren(QPushButton)]
    for label in ("Copy support bundle", "Source", "Report an issue"):
        report.check(label in buttons, f"the {label!r} button is present")
    toggles = [b for b in pane4.findChildren(type(pane4._auto_check)) if b.isCheckable()]
    report.check(bool(toggles), "the Check automatically toggle renders as a checkable control")
    bundle_btn = next(
        b for b in pane4.findChildren(QPushButton) if b.text() == "Copy support bundle"
    )
    clipboard = QGuiApplication.clipboard()
    bundle_btn.click()
    for _ in range(5):
        app.processEvents()
    bundle = clipboard.text()
    report.check("version:" in bundle, "the copied bundle carries the version")
    report.check("identity:" in bundle, "the copied bundle carries the identity section")
    token = str(getattr(cfg.dataverse, "api_token", "") or "").strip()
    if token:
        report.check(token not in bundle, "the copied bundle never carries the API token")
    else:
        report.check("api token:" in bundle, "the copied bundle names the token state")
    edge4 = _right_most_edge(pane4)
    report.check(
        edge4 <= 960,
        "nothing clipped at 960 px wide (support actions)",
        f"rightmost {edge4:.0f} px",
    )
    save_artifact(pane4, "about-support-actions.png")
    pane4.close()

    # Fifth pass: a real click on Check for updates must keep the button
    # and say a short unavailable message (dv-fu4m: the button used to
    # vanish on the checking/unavailable path, leaving no way to retry).
    _pass_unavailable_check(app, cfg, report)
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
