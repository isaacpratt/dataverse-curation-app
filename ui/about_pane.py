"""About pane: app identity, release notes, updates and support links.

About is a Settings page (dv-mqts): no Back button - Settings owns the
navigation. The old environment dump became a live "Copy support bundle"
action (dv-9a40), regenerated at click time without the API token; the
Releases feed (``ui/release_notes.py``) shows what shipped without a
second copy of ``CHANGELOG.md`` that could drift.
"""

from typing import Any, ClassVar

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap, QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ui.i18n import t
from ui.links import ISSUES_URL, RELEASES_URL, SOURCE_URL
from ui.support_bundle import build_support_bundle, tilde_path
from ui.theme import (
    ACTIVE_THEME,
    TEXT_SUBTLE,
    transparent_surface_qss,
)
from ui.widgets import (
    TimerOwnerMixin,
    ToggleSwitch,
    make_action_button,
    make_body_label,
    make_caption_label,
    make_icon_button,
    make_page_heading,
    make_progress_bar,
    set_icon,
    set_sheet,
)


def _app_version() -> str:
    try:
        from engine import __version__

        return str(__version__)
    except Exception:
        return "0.1.0"


def _paths_caption() -> str:
    """Return the ~-shorthand config/workspace paths shown under the title."""
    import json
    from pathlib import Path

    try:
        from curation.config import resolve_config_path

        config_path = resolve_config_path(None)
    except Exception:
        config_path = Path("config.json")
    workspace = ""
    try:
        data = json.loads(Path(config_path).read_text(encoding="utf-8"))
        workspace = str((data.get("app") or {}).get("workspace") or "")
    except Exception:
        workspace = ""
    config_shown = tilde_path(config_path)
    if workspace:
        return t("about.paths_both", config=config_shown, workspace=tilde_path(workspace))
    return t("about.paths_config_only", config=config_shown)


class AboutPane(TimerOwnerMixin, QWidget):
    """App identity, the release changelog and the update check."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # Scoped to self: a bare `background` rule would act subtree-wide
        # and override app-level backgrounds below this pane.
        self.setObjectName("AboutPane")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        set_sheet(self, "page_background", ("AboutPane",))

        # Updates section state (the feed logic lives in ui/updater.py).
        self._update_state = (
            "idle"  # idle|checking|unavailable|up_to_date|available|downloading|ready|failed
        )
        self._update_version: str | None = None
        self._update_pending_info = None  # velopack UpdateInfo after a successful download
        self._check_worker: Any = None
        self._download_worker: Any = None

        # Changelog state (the fetch lives in ui/release_notes.py).
        self._notes_worker: Any = None
        self._changelog_requested = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(16)

        # Shared page-heading contract (HeadlineLG theme token)
        # same title look as Settings, Review configuration and Log.
        heading, _subtitle = make_page_heading(t("about.heading"))
        outer.addWidget(heading)

        card = QFrame()
        card.setObjectName("Card")
        set_sheet(card, "surface_frame", "SURFACE_CARD", "BORDER_SUBTLE", selector="QFrame#Card")
        body = QVBoxLayout(card)
        body.setContentsMargins(20, 20, 20, 20)
        body.setSpacing(10)

        title = QLabel(
            t(
                "about.title",
                version=_app_version(),
                muted=TEXT_SUBTLE,
            )
        )
        title.setTextFormat(Qt.TextFormat.RichText)
        # The product title wears the theme's HeadlineMD token (16px
        # semibold) - the app's card-title look, with no inline style.
        title.setObjectName("HeadlineMD")
        title.setWordWrap(True)
        # App mark beside the title (2026-10-06 Dataverse Docent rebrand;
        # 2026-10-07 bumped to the icon's native 64×64).
        head_row = QHBoxLayout()
        head_row.setSpacing(12)
        head_row.setContentsMargins(0, 0, 0, 0)
        mark = QLabel()
        mark.setObjectName("DocentMark")
        try:
            from ui.theme import app_icon_path

            pix = QPixmap(app_icon_path(ACTIVE_THEME))
            if not pix.isNull():
                mark.setPixmap(pix.scaledToHeight(64, Qt.TransformationMode.SmoothTransformation))
        except Exception:
            pass
        mark.setStyleSheet(transparent_surface_qss("DocentMark", theme=ACTIVE_THEME))
        mark.setFixedWidth(64)
        head_row.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.addWidget(title, 0, Qt.AlignmentFlag.AlignVCenter)
        paths_label = make_caption_label(_paths_caption())
        paths_label.setObjectName("CaptionSM")
        title_col.addWidget(paths_label, 0, Qt.AlignmentFlag.AlignVCenter)
        head_row.addLayout(title_col, 1)
        body.addLayout(head_row)

        body.addWidget(self._build_changelog_section(), 1)

        updates = self._build_updates_section()
        body.addWidget(updates)

        try:
            from ui.theme import selectable_labels

            selectable_labels(card)
        except Exception:
            pass
        outer.addWidget(card)
        footer = make_caption_label(t("about.footer"))
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        outer.addWidget(footer)
        outer.addStretch(1)

    def _restore_bundle_button(self, text: str) -> None:
        try:
            self._bundle_button.setText(text)
        except RuntimeError:
            pass

    def _on_copy_bundle(self) -> None:
        """Copy the support bundle, rebuilt from live state at click time."""
        from PySide6.QtGui import QGuiApplication

        try:
            bundle = build_support_bundle(None)
        except Exception:
            bundle = ""
        if bundle:
            try:
                QGuiApplication.clipboard().setText(bundle)
            except Exception:
                pass
        original = t("help.support_bundle")
        self._bundle_button.setText(t("help.support_copied"))
        self._owned_timer(1500, lambda: self._restore_bundle_button(original))

    def _on_auto_check_toggled(self, checked: bool) -> None:
        try:
            import ui.updater as _updater

            _updater.set_auto_check_enabled(bool(checked))
        except Exception:
            pass

    # -- Changelog -----------------------------------------------------

    def _build_changelog_section(self) -> QFrame:
        """Build the release-notes block: heading, two actions, the notes."""
        block = QFrame()
        block.setObjectName("ChangelogBlock")
        block.setStyleSheet(transparent_surface_qss("ChangelogBlock", theme=ACTIVE_THEME))
        layout = QVBoxLayout(block)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 0, 0, 0)
        head = QLabel(t("about.changelog.title"))
        head.setObjectName("LabelMD")
        row.addWidget(head)
        row.addStretch(1)
        all_btn = make_action_button(t("about.changelog.all_releases"), kind="secondary", size="sm")
        all_btn.setToolTip(t("about.changelog.all_releases_tip"))
        all_btn.setAccessibleName(t("about.changelog.all_releases"))
        set_icon(all_btn, "open_external")
        all_btn.clicked.connect(lambda: self._open_url(RELEASES_URL))
        row.addWidget(all_btn)
        refresh_btn = make_icon_button(
            "refresh",
            t("about.changelog.refresh_tip"),
            accessible_name=t("about.changelog.refresh"),
        )
        refresh_btn.clicked.connect(lambda: self._start_changelog_load(force=True))
        row.addWidget(refresh_btn)
        layout.addLayout(row)

        self._changelog = QTextBrowser()
        self._changelog.setObjectName("ChangelogView")
        # The card behind the notes is the surface, so the browser is the
        # same fill with an invisible edge: no second frame inside the card.
        set_sheet(
            self._changelog,
            "surface_frame",
            "SURFACE_CARD",
            "SURFACE_CARD",
            selector="QTextBrowser#ChangelogView",
        )
        self._changelog.setFrameShape(QFrame.Shape.NoFrame)
        self._changelog.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._changelog.setOpenExternalLinks(True)
        self._changelog.setMinimumHeight(150)
        self._changelog.setMaximumHeight(240)
        self._changelog.document().setDocumentMargin(4)
        self._changelog.setPlainText(t("about.changelog.loading"))
        layout.addWidget(self._changelog, 1)
        return block

    def _start_changelog_load(self, *, force: bool = False) -> None:
        """Fetch the release notes off the GUI thread (cached per workspace)."""
        import ui.release_notes as _notes

        if self._notes_worker is not None and self._notes_worker.isRunning():
            return
        self._changelog.setPlainText(t("about.changelog.loading"))
        worker = _notes.ReleaseNotesWorker(force=force)
        worker.finished.connect(self._on_changelog_loaded)
        self._notes_worker = worker
        worker.start()

    def _on_changelog_loaded(self, outcome: dict[str, Any]) -> None:
        releases = [item for item in outcome.get("releases") or [] if isinstance(item, dict)]
        status = str(outcome.get("status") or "")
        if not releases:
            key = "about.changelog.offline" if status == "unavailable" else "about.changelog.empty"
            self._changelog.setPlainText(t(key))
            return
        blocks: list[str] = []
        for item in releases:
            version = str(item.get("version") or "").strip()
            published = str(item.get("published") or "").strip()
            body = str(item.get("body") or "").strip()
            head = f"### {version}"
            if published:
                head = f"{head} · {published}"
            blocks.append(f"{head}\n\n{body}" if body else head)
        self._changelog.setMarkdown("\n\n---\n\n".join(blocks))

    def showEvent(self, event: QShowEvent) -> None:
        """Load the changelog the first time the About tab is shown."""
        super().showEvent(event)
        if not self._changelog_requested:
            self._changelog_requested = True
            self._start_changelog_load()

    @staticmethod
    def _open_url(url: str) -> None:
        try:
            QDesktopServices.openUrl(QUrl(url))
        except Exception:
            pass

    # -- Updates -------------------------------------------------------

    def _build_updates_section(self) -> QFrame:
        """Build the Updates block: status, last check, one action button, a bar."""
        import ui.updater as _updater

        card = QFrame()
        card.setObjectName("UpdatesCard")
        card.setStyleSheet(transparent_surface_qss("UpdatesCard", theme=ACTIVE_THEME))
        layout = QVBoxLayout(card)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(6)

        divider = QFrame()
        divider.setObjectName("UpdatesDivider")
        divider.setFixedHeight(1)
        # theme-allow: hairline divider tinted with the shared border role,
        # nothing the kit owns (no card/badge/label mixin matches a bare rule)
        set_sheet(divider, "rule", "QFrame", "BORDER_SUBTLE")
        layout.addWidget(divider)

        head = QLabel(t("about.updates.title"))
        head.setObjectName("LabelMD")
        layout.addWidget(head)

        self._update_status = make_body_label("")
        self._update_status.setObjectName("BodySM")
        layout.addWidget(self._update_status)

        self._update_last_checked = make_body_label("")
        self._update_last_checked.setObjectName("CaptionSM")
        layout.addWidget(self._update_last_checked)

        self._update_progress = make_progress_bar(height=6)
        self._update_progress.setVisible(False)
        self._update_progress.setRange(0, 100)
        layout.addWidget(self._update_progress)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 0, 0, 0)
        self._update_button = make_action_button(t("about.updates.check_now"), kind="primary")
        self._update_button.clicked.connect(self._on_update_button)
        row.addWidget(self._update_button)
        # Support actions live beside the update action (dv-9a40): the
        # bundle is built at click time, so what you copy is what is true now.
        self._bundle_button = make_action_button(t("help.support_bundle"), kind="secondary")
        self._bundle_button.setToolTip(t("help.support_bundle_tip"))
        self._bundle_button.clicked.connect(self._on_copy_bundle)
        row.addWidget(self._bundle_button)
        source_btn = make_action_button(t("about.source"), kind="secondary")
        set_icon(source_btn, "open_external")
        source_btn.clicked.connect(lambda: self._open_url(SOURCE_URL))
        row.addWidget(source_btn)
        issue_btn = make_action_button(t("about.report_issue"), kind="secondary")
        set_icon(issue_btn, "open_external")
        issue_btn.clicked.connect(lambda: self._open_url(ISSUES_URL))
        row.addWidget(issue_btn)
        row.addStretch(1)
        layout.addLayout(row)

        auto_row = QHBoxLayout()
        auto_row.setSpacing(8)
        auto_row.setContentsMargins(0, 0, 0, 0)
        self._auto_check = ToggleSwitch()
        self._auto_check.setAccessibleName(t("about.updates.check_automatically"))
        self._auto_check.setToolTip(t("about.updates.check_automatically_tip"))
        try:
            import ui.updater as _updater

            self._auto_check.setChecked(_updater.auto_check_enabled())
        except Exception:
            self._auto_check.setChecked(True)
        self._auto_check.toggled.connect(self._on_auto_check_toggled)
        auto_label = QLabel(t("about.updates.check_automatically"))
        auto_label.setObjectName("BodySM")
        auto_row.addWidget(self._auto_check)
        auto_row.addWidget(auto_label)
        auto_row.addStretch(1)
        layout.addLayout(auto_row)

        try:
            _updater.bus().stateChanged.connect(self._refresh_update_ui)
        except Exception:
            pass
        self._refresh_update_ui()
        return card

    # -- Updates section -----------------------------------------------

    _REASON_KEYS: ClassVar[dict[str, str]] = {
        "network": "about.updates.reason_network",
        "timeout": "about.updates.reason_timeout",
        "rate_limited": "about.updates.reason_rate_limited",
        "feed": "about.updates.reason_feed",
        "unknown": "about.updates.reason_unknown",
    }

    def _reason_text(self, reason: str | None) -> str:
        key = self._REASON_KEYS.get(reason or "unknown", self._REASON_KEYS["unknown"])
        try:
            return t(key)
        except Exception:
            return t("about.updates.reason_unknown")

    def _format_checked(self) -> str:
        import time as _time

        import ui.updater as _updater

        stamp = _updater.last_checked_at()
        if stamp is None:
            return t("about.updates.never_checked")
        shown = _time.strftime("%Y-%m-%d %H:%M", _time.localtime(stamp))
        return t("about.updates.last_checked", when=shown)

    def _set_update_controls(
        self,
        *,
        status: str,
        button: str | None,
        button_enabled: bool = True,
        show_progress: bool = False,
        progress: int | None = None,
    ) -> None:
        self._update_status.setText(status)
        self._update_last_checked.setText(self._format_checked())
        if progress is not None:
            self._update_progress.setValue(progress)
        self._update_progress.setVisible(show_progress)
        if button is None:
            self._update_button.setVisible(False)
        else:
            self._update_button.setVisible(True)
            self._update_button.setText(button)
            self._update_button.setEnabled(button_enabled)

    def _refresh_update_ui(self) -> None:
        import ui.updater as _updater

        if self._update_state == "downloading":
            return  # the download owns the bar until it finishes
        pending = _updater.pending_version()
        if pending or self._update_state == "ready":
            version = pending or self._update_version or ""
            self._update_state = "ready"
            self._update_version = version
            self._set_update_controls(
                status=t("about.updates.ready", version=version),
                button=t("about.updates.restart_now", version=version),
            )
            return
        if self._update_state == "unavailable":
            self._set_update_controls(status=t("about.updates.unavailable"), button=None)
            return
        if self._update_state in ("failed", "cooldown"):
            # The status line already says what happened; only refresh the clock.
            self._update_last_checked.setText(self._format_checked())
            return
        if self._update_state in ("available", "checking"):
            return
        if self._update_state == "idle":
            status = t("about.updates.up_to_date")
            if _updater.last_checked_at() is None:
                status = t("about.updates.never_checked")
            self._set_update_controls(
                status=status,
                button=t("about.updates.check_now"),
            )

    def _on_update_button(self) -> None:
        state = self._update_state
        if state == "available":
            self._start_download()
            return
        if state == "ready":
            self._restart_and_install()
            return
        self._start_check(force=True)

    def _start_check(self, *, force: bool) -> None:
        import ui.updater as _updater

        if self._check_worker is not None and self._check_worker.isRunning():
            return
        self._update_state = "checking"
        self._set_update_controls(
            status=t("about.updates.checking"),
            button=t("about.updates.checking"),
            button_enabled=False,
        )
        worker = _updater.UpdateCheckWorker(force=force)
        worker.finished.connect(self._on_check_finished)
        self._check_worker = worker
        worker.start()

    def _on_check_finished(self, outcome: dict[str, Any]) -> None:
        import ui.updater as _updater

        status = outcome.get("status")
        version = outcome.get("version")
        try:
            if status == "update_available":
                self._update_state = "available"
                self._update_version = version
                self._set_update_controls(
                    status=t("about.updates.available", version=version),
                    button=t("about.updates.download", version=version),
                )
            elif status == "unavailable":
                self._update_state = "unavailable"
                self._set_update_controls(status=t("about.updates.unavailable"), button=None)
            elif status == "failed":
                self._update_state = "failed"
                self._set_update_controls(
                    status=t(
                        "about.updates.failed", reason=self._reason_text(outcome.get("reason"))
                    ),
                    button=t("about.updates.check_now"),
                )
            elif status == "cooldown":
                # A second press inside the manual cooldown: keep the offer
                # calm and say the check just happened, no error state.
                self._update_state = "cooldown"
                self._set_update_controls(
                    status=t("about.updates.checked_just_now"),
                    button=t("about.updates.check_now"),
                )
            else:  # up_to_date | cached
                self._update_state = "up_to_date"
                self._set_update_controls(
                    status=t("about.updates.up_to_date"),
                    button=t("about.updates.check_now"),
                )
        finally:
            _updater.notify_state_changed()

    def _start_download(self) -> None:
        import ui.updater as _updater

        self._update_state = "downloading"
        version = self._update_version or ""
        self._set_update_controls(
            status=t("about.updates.downloading", version=version, percent="0"),
            button=None,
            show_progress=True,
            progress=0,
        )
        worker = _updater.UpdateDownloadWorker(info=None)
        worker.progress.connect(self._on_download_progress)
        worker.finished.connect(self._on_download_finished)
        self._download_worker = worker
        worker.start()

    def _on_download_progress(self, percent: int) -> None:
        version = self._update_version or ""
        self._update_progress.setValue(percent)
        self._update_status.setText(
            t("about.updates.downloading", version=version, percent=percent)
        )

    def _on_download_finished(self, ok: bool) -> None:
        import ui.updater as _updater

        version = self._update_version or ""
        self._update_pending_info = self._download_worker.info if self._download_worker else None
        if ok:
            self._update_state = "ready"
            self._update_progress.setVisible(False)
            self._set_update_controls(
                status=t("about.updates.ready", version=version),
                button=t("about.updates.restart_now", version=version),
            )
        else:
            self._update_state = "failed"
            self._update_progress.setVisible(False)
            self._set_update_controls(
                status=t("about.updates.check_failed_download"),
                button=t("about.updates.check_now"),
            )
        _updater.notify_state_changed()

    def _restart_and_install(self) -> None:
        from PySide6.QtWidgets import QApplication

        import ui.updater as _updater

        manager = _updater.make_update_manager()
        if manager is not None:
            _updater.apply_update_on_restart(manager, self._update_pending_info)
        app = QApplication.instance()
        if app is not None:
            app.quit()
