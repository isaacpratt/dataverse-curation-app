"""Probe: the About pane shows the Updates section and stays inside 960 px.

The updater is stubbed at the module boundary (no network, no velopack
import): one pass with the feed up-to-date, one pass with an update
already downloaded and pending a restart, and one pass with a changelog
outcome carrying a prerelease release (heading, date, body) instead of
the empty state. Every pass must find the same card, the same one
button, and nothing that clips at 960 px wide. The scene is captured to
PNG for the release notes.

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
    return report.finish()


if __name__ == "__main__":
    sys.exit(main())
