"""About pane: app identity, release notes, updates and support links.

About is a Settings page (dv-mqts): no Back button - Settings owns the
navigation. The old environment dump became a live "Copy support bundle"
action (dv-9a40), regenerated at click time without the API token; the
Releases feed (``ui/release_notes.py``) shows what shipped without a
second copy of ``CHANGELOG.md`` that could drift.
"""

from typing import Any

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
    FIELD_GAP,
    TEXT_SUBTLE,
    transparent_surface_qss,
)
from ui.widgets import (
    TimerOwnerMixin,
    ToggleSwitch,
    make_action_button,
    make_caption_label,
    make_icon_button,
    make_page_section_heading,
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


def _config_path_text() -> str:
    """Return the ~-shorthand path of the config file this run reads."""
    from pathlib import Path

    try:
        from curation.config import resolve_config_path

        config = resolve_config_path(None)
    except Exception:
        config = Path("config.json")
    return tilde_path(config)


def _workspace_path_text() -> str:
    """Return the ~-shorthand workspace from the active config, or ''."""
    from pathlib import Path

    try:
        from curation.config import resolve_config_path

        config = resolve_config_path(None)
        import json

        data = json.loads(Path(config).read_text(encoding="utf-8"))
        workspace = str((data.get("app") or {}).get("workspace") or "")
    except Exception:
        workspace = ""
    return tilde_path(workspace) if workspace else ""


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

        # The host card already insets the page (16/12) and the pages in the
        # Settings stack share one rhythm: rows sit FIELD_GAP apart and a
        # section heading carries SECTION_GAP above it (dv-sf2d). No page
        # heading here — the settings card band owns the page title.
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(FIELD_GAP)

        body = QVBoxLayout()
        body.setSpacing(FIELD_GAP)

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
        head_row.addLayout(title_col, 1)
        body.addLayout(head_row)

        # Licence / no-telemetry notice (moved up from the old footer, dv-
        # fu4m): one line under the title, then the paths this run reads —
        # config always, workspace only when the config sets one.
        notice = make_caption_label(t("about.footer"))
        notice.setObjectName("CaptionSM")
        body.addWidget(notice)

        config_line = make_caption_label(t("about.config_path", config=_config_path_text()))
        config_line.setObjectName("CaptionSM")
        body.addWidget(config_line)

        workspace_text = _workspace_path_text()
        self._workspace_line = make_caption_label(
            t("about.workspace_path", workspace=workspace_text or "…")
        )
        self._workspace_line.setObjectName("CaptionSM")
        self._workspace_line.setVisible(bool(workspace_text))
        body.addWidget(self._workspace_line)

        self._build_updates_section(body)

        body.addWidget(self._build_changelog_section(), 0)

        try:
            from ui.theme import selectable_labels

            selectable_labels(self)
        except Exception:
            pass
        outer.addLayout(body)
        # Absorb the pane's extra height here so the page rows stay on the
        # shared rhythm instead of spreading out to fill the tab.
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
        if not bundle:
            return
        try:
            QGuiApplication.clipboard().setText(bundle)
        except Exception:
            return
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
        """Build the What's new block: heading, actions, the notes (dv-fu4m)."""
        block = QFrame()
        block.setObjectName("ChangelogBlock")
        block.setStyleSheet(transparent_surface_qss("ChangelogBlock", theme=ACTIVE_THEME))
        layout = QVBoxLayout(block)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(FIELD_GAP)

        layout.addWidget(make_page_section_heading(t("about.changelog.title")))

        row = QHBoxLayout()
        row.setSpacing(8)
        row.setContentsMargins(0, 0, 0, 0)
        all_btn = make_action_button(t("about.changelog.all_releases"), kind="secondary", size="sm")
        all_btn.setToolTip(t("about.changelog.all_releases_tip"))
        all_btn.setAccessibleName(t("about.changelog.all_releases"))
        set_icon(all_btn, "open_external")
        all_btn.clicked.connect(lambda: self._open_url(RELEASES_URL))
        row.addWidget(all_btn)
        source_btn = make_action_button(t("about.source"), kind="secondary")
        set_icon(source_btn, "open_external")
        source_btn.setAccessibleName(t("about.source"))
        source_btn.clicked.connect(lambda: self._open_url(SOURCE_URL))
        row.addWidget(source_btn)
        issue_btn = make_action_button(t("about.report_issue"), kind="secondary")
        set_icon(issue_btn, "open_external")
        issue_btn.setAccessibleName(t("about.report_issue"))
        issue_btn.clicked.connect(lambda: self._open_url(ISSUES_URL))
        row.addWidget(issue_btn)
        row.addStretch(1)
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

    def _build_updates_section(self, layout: QVBoxLayout) -> None:
        """Build the Updates block into ``layout`` (mockup D).

        One status line (the last-checked fact plus the automatic-check
        facts, said once), the action row (check/download/restart plus
        the support bundle), and the automatic-check toggle.
        """
        import ui.updater as _updater

        layout.addWidget(make_page_section_heading(t("about.updates.title")))

        self._update_last_checked = make_caption_label("")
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
        row.addStretch(1)
        layout.addLayout(row)

        auto_row = QHBoxLayout()
        auto_row.setSpacing(8)
        auto_row.setContentsMargins(0, 0, 0, 0)
        self._auto_check = ToggleSwitch()
        self._auto_check.setAccessibleName(t("about.updates.check_automatically"))
        self._auto_check.setToolTip(t("about.updates.check_automatically_tip"))
        try:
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

    # -- Updates section -----------------------------------------------

    def _format_checked(self) -> str:
        import time as _time

        import ui.updater as _updater

        stamp = _updater.last_checked_at()
        if stamp is None:
            when = "never"
        else:
            when = _time.strftime("%Y-%m-%d %H:%M", _time.localtime(stamp))
        return t("about.updates.caption_last_checked", when=when)

    def _set_update_controls(
        self,
        *,
        button: str | None = None,
        button_enabled: bool = True,
        show_progress: bool = False,
        progress: int | None = None,
        status: str | None = None,
    ) -> None:
        """Refresh the update action row without ever hiding the button.

        ``button`` replaces the button label when given (None keeps the
        current label); ``button_enabled`` applies in both cases. ``status``
        when non-None replaces the status caption (checking, unavailable,
        failed or up-to-date); None keeps the last-checked caption. The
        progress bar is the busy signal for a download.
        """
        self._update_button.setVisible(True)  # dv-fu4m: never hide the action
        if button is not None:
            self._update_button.setText(button)
        self._update_button.setEnabled(button_enabled)
        if status is not None:
            self._update_last_checked.setText(status)
        else:
            self._update_last_checked.setText(self._format_checked())
        self._update_progress.setVisible(show_progress)
        if progress is not None:
            self._update_progress.setValue(progress)

    def _refresh_update_ui(self) -> None:
        import ui.updater as _updater

        if self._update_state == "downloading":
            return  # the download owns the bar until it finishes
        if self._update_state in ("available", "ready"):
            version = self._update_version or ""
            if self._update_state == "available":
                self._set_update_controls(
                    button=t("about.updates.download", version=version),
                )
            else:
                self._set_update_controls(
                    button=t("about.updates.restart_now", version=version),
                )
            return
        pending = _updater.pending_version()
        if pending:
            # A completed download is pending restart.
            self._update_state = "ready"
            self._update_version = pending
            self._set_update_controls(
                button=t("about.updates.restart_now", version=pending),
            )
            return
        if self._update_state == "checking":
            # dv-fu4m: the button stays put, disabled, while a check runs.
            self._set_update_controls(
                button=t("about.updates.checking"),
                button_enabled=False,
                status=t("about.updates.checking"),
            )
            return
        if self._update_state == "unavailable":
            self._set_update_controls(
                button=t("about.updates.check_now"),
                status=t("about.updates.unavailable"),
            )
            return
        if self._update_state == "failed":
            self._set_update_controls(
                button=t("about.updates.check_now"),
                status=t("about.updates.failed"),
            )
            return
        if self._update_state == "up_to_date":
            # "Up to date" beside the last-checked fact, one line (dv-fu4m).
            self._set_update_controls(
                button=t("about.updates.check_now"),
                status=f"{t('about.updates.up_to_date')} · {self._format_checked()}",
            )
            return
        # idle | cooldown
        self._set_update_controls(button=t("about.updates.check_now"))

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
            button=t("about.updates.checking"),
            button_enabled=False,
            status=t("about.updates.checking"),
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
                    button=t("about.updates.download", version=version),
                )
            elif status == "unavailable":
                self._update_state = "unavailable"
                self._set_update_controls(
                    button=t("about.updates.check_now"),
                    status=t("about.updates.unavailable"),
                )
            elif status == "failed":
                self._update_state = "failed"
                self._set_update_controls(
                    button=t("about.updates.check_now"),
                    status=t("about.updates.failed"),
                )
            elif status == "cooldown":
                # A second press inside the manual cooldown: keep the offer
                # calm and say the check just happened, no error state.
                self._update_state = "cooldown"
                self._set_update_controls(button=t("about.updates.check_now"))
            else:  # up_to_date | cached
                self._update_state = "up_to_date"
                self._set_update_controls(
                    button=t("about.updates.check_now"),
                    status=f"{t('about.updates.up_to_date')} · {self._format_checked()}",
                )
        finally:
            _updater.notify_state_changed()

    def _start_download(self) -> None:
        import ui.updater as _updater

        self._update_state = "downloading"
        # The progress bar is the busy signal; the button keeps its label
        # and is disabled so a click cannot restart the worker mid-download.
        self._set_update_controls(
            button=None,
            button_enabled=False,
            show_progress=True,
            progress=0,
        )
        worker = _updater.UpdateDownloadWorker(info=None)
        worker.progress.connect(self._on_download_progress)
        worker.finished.connect(self._on_download_finished)
        self._download_worker = worker
        worker.start()

    def _on_download_progress(self, percent: int) -> None:
        self._update_progress.setValue(percent)

    def _on_download_finished(self, ok: bool) -> None:
        import ui.updater as _updater

        version = self._update_version or ""
        self._update_pending_info = self._download_worker.info if self._download_worker else None
        if ok:
            self._update_state = "ready"
            self._update_progress.setVisible(False)
            self._set_update_controls(
                button=t("about.updates.restart_now", version=version),
            )
        else:
            self._update_state = "failed"
            self._update_progress.setVisible(False)
            self._set_update_controls(button=t("about.updates.check_now"))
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
