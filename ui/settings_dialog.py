"""Settings pane: Dataverse chooser, credentials, workspace and tools.

The curator picks which Dataverse to work against (preset for the Borealis
demo at demo.borealisdata.ca plus a Custom entry for any other instance),
enters an API token/collection alias, and chooses a local workspace.
Persists to config.json via config.Config.

Presented as a non-modal stack page (not a blocking dialog). Settings
save automatically (dv-l8wf): edits persist debounced on change and on
finish-editing, the theme switch persists immediately, and a status
line reports the last save or validation problem inline — there is no
Save button and no leave-guard dialog. Closed via the Settings nav
toggle (no Close button by design).
"""

from __future__ import annotations

import importlib.metadata
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

import requests
from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QShowEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidgetItem,
    QSizePolicy,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from curation.client import DataverseClient
from curation.config import (
    Config,
    all_preset_entries,
    normalise_base_url,
    resolve_config_path,
    save_user_preset,
)
from ui.dialogs import (
    confirm,
    show_critical,
    show_info,
    show_warning,
)
from ui.i18n import t
from ui.support_bundle import set_last_identity, tilde_path
from ui.table_layout import TableLayout
from ui.theme import (
    enable_table_copy,
    role,
    selectable_labels,
    transparent_surface_qss,
)
from ui.widgets import (
    AppTable,
    make_action_button,
    make_caption_label,
    make_card,
    make_combo,
    make_field_label,
    make_icon_button,
    make_icon_text_button,
    make_line_edit,
    make_list,
    make_section_heading,
    set_flush_table_style,
    set_sheet,
)
from ui.workers import register_worker
from ui.workspace_change_dialog import ask_workspace_change


def _open_path(path: Path) -> None:
    """Open a file path in the OS file manager / default app."""
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices

    try:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
    except Exception:
        pass


class _ShellWorker(QThread):
    """One blocking call (pip / connection probe) off the GUI thread."""

    done = Signal(bool, str, str)  # ok, title, message

    def __init__(
        self,
        func: Callable[[], tuple[bool, str, str]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._func = func

    def run(self) -> None:
        try:
            ok, title, message = self._func()
        except Exception as exc:  # never leave the UI hanging silently
            ok, title, message = (
                False,
                t("settings.extensions.dialog_title"),
                t("settings.extensions.shell_failed", exc=exc),
            )
        self.done.emit(ok, title, message)


class _SizeWorker(QThread):
    """Compute package sizes off the GUI thread; emits dict[size-key → human size]."""

    done = Signal(dict)

    def __init__(
        self,
        func: Callable[[], dict[str, str]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._func = func

    def run(self) -> None:
        try:
            result = self._func()
        except Exception:
            result = {}
        self.done.emit(result if isinstance(result, dict) else {})


class _ProbeWorker(QThread):
    """Resolve package install states off the GUI thread; emits a result dict."""

    done = Signal(dict)

    def __init__(
        self,
        func: Callable[[], dict[str, tuple[bool | None, str, str]]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._func = func

    def run(self) -> None:
        try:
            result = self._func()
        except Exception:
            result = {}
        self.done.emit(result)


class SettingsPane(QWidget):
    """Edit dataverse.base_url/api_token/subtree, app.workspace and tool paths.

    Persists to config.json automatically on edit (dv-l8wf).
    """

    saved = Signal()
    # Emitted after any successful autosave persist.
    # MainWindow refreshes the dashboard from this without closing the pane.
    configurationChanged = Signal()

    # Format-check libraries (pip name, import name, description).
    # The shipped build carries all of them; the list keeps install status
    # visible in Settings. Required scanners (piigex, hush-scan) are bundled
    # too and shown here for the same reason.
    EXTENSIONS: ClassVar[list[tuple[str, str, str]]] = [
        ("pyreadstat", "pyreadstat", t("settings.extensions.used_pyreadstat")),
        ("netCDF4", "netCDF4", t("settings.extensions.used_netcdf4")),
        ("h5py", "h5py", t("settings.extensions.used_h5py")),
        ("tifffile", "tifffile", t("settings.extensions.used_tifffile")),
        ("Pillow", "PIL", t("settings.extensions.used_pillow")),
        ("pypdf", "pypdf", t("settings.extensions.used_pypdf")),
        ("lxml", "lxml", t("settings.extensions.used_lxml")),
        ("openpyxl", "openpyxl", t("settings.extensions.used_openpyxl")),
        ("chardet", "chardet", t("settings.extensions.used_chardet")),
        ("piigex", "piigex", t("settings.extensions.used_piigex")),
        ("hush-scan", "hush", t("settings.extensions.used_hush")),
    ]

    def __init__(self, config: Config, parent: QWidget | None = None) -> None:  # noqa: C901 - form assembly grew with the identity card
        super().__init__(parent)
        self._config = config
        # Scoped to self: a bare `background` rule would act subtree-wide
        # and override app-level backgrounds (e.g. the extensions table).
        self.setObjectName("SettingsDialog")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        set_sheet(self, "page_background", ("SettingsDialog",))
        # Baseline-based dirty tracking: capture the saved values after a
        # reload, compare on every edit, and guard every exit.
        self._loading = False
        self._dirty = False
        self._baseline: dict[str, str] = {}
        # The (base_url, token) pair Test connection last saw rejected
        # (401/403). persist() refuses to save that exact pair again;
        # editing either field leaves the pair, so saving flows (dv-oq4q).
        self._rejected_token_pair: tuple[str, str] | None = None
        # Theme a running fade will repaint to, if any. _apply_theme
        # dedupes only against this target, and its generation guard
        # supersedes a fade a rapid toggle-back has overtaken (dv-8rux).
        self._pending_theme: str | None = None
        self._fade_gen: int = 0

        outer = QVBoxLayout()
        # 20px top/bottom (was 24): the page fits a standard viewport without
        # a scrollbar on General (2026-11-25).
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(16)

        tabs = QTabWidget()
        self._tabs = tabs
        # The tab bar is hidden: the vertical navigation on the left is the
        # one tab strip (dv-mqts). The QTabWidget stays as the page host so
        # the page widgets, the Extensions height sync and indexOf keep
        # working unchanged.
        tabs.tabBar().hide()

        # Connection page: Dataverse form, Test connection, the Signed in
        # identity card, Workspace and Appearance sections.
        connection_page = QWidget()
        # Pages must fill the tab widget, not shrink to their content
        # (dv-ub0: the Extensions page was rendering 640x480 inside a
        # 1016x693 stack, clipping the table's last row).
        connection_page.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        form = QFormLayout(connection_page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setSpacing(12)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(12)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFormAlignment(Qt.AlignmentFlag.AlignTop)

        # Field labels wear the LabelStrongSM token: small and semibold on
        # the primary text colour, so each label scans before its field.
        dataverse_heading = make_section_heading(t("settings.sections.dataverse"))
        # The breathing room under the heading, as a margin rather than
        # as padding painted into the label.
        dataverse_heading.setContentsMargins(0, 8, 0, 0)
        form.addRow(dataverse_heading)
        self.preset_combo = make_combo(
            [label for label, _url in all_preset_entries()], min_width=200
        )
        self.preset_combo.setToolTip(t("settings.fields.preset_caption"))
        form.addRow(make_field_label(t("settings.fields.preset")), self.preset_combo)

        self.url_edit = make_line_edit(t("settings.fields.url_placeholder"))
        form.addRow(make_field_label(t("settings.fields.url")), self.url_edit)
        # "Save as preset" affordance for a custom Base URL (dv-9a40).
        self._url_custom_save_btn = make_action_button(
            t("settings.presets.save"), kind="secondary", size="sm"
        )
        self._url_custom_save_btn.setVisible(False)
        self._url_custom_save_btn.clicked.connect(self._save_url_as_preset)
        form.addRow("", self._url_custom_save_btn)
        self.url_edit.textChanged.connect(self._on_url_custom_changed)

        self.token_edit = make_line_edit(t("settings.fields.token_placeholder"), password=True)
        token_row = QHBoxLayout()
        token_row.setContentsMargins(0, 0, 0, 0)
        token_row.setSpacing(4)
        token_row.addWidget(self.token_edit, 1)
        self._token_toggle = make_icon_button("eye", t("settings.connection.show_token"))
        self._token_toggle.setCheckable(True)
        self._token_toggle.toggled.connect(self._on_toggle_token_visibility)
        token_row.addWidget(self._token_toggle)
        form.addRow(make_field_label(t("settings.fields.token")), token_row)
        # Token storage caption + "Where do I get a token?" link, where
        # the storage question lives.
        self._token_storage_label = make_caption_label(self._token_storage_caption())
        token_info_row = QHBoxLayout()
        token_info_row.setContentsMargins(0, 0, 0, 0)
        token_info_row.addWidget(self._token_storage_label, 1)
        self._get_token_btn = make_icon_text_button(
            t("settings.connection.token_get_help"),
            "open_external",
            kind="cell",
            size="sm",
        )
        self._get_token_btn.clicked.connect(self._open_token_help)
        token_info_row.addWidget(self._get_token_btn)
        form.addRow("", token_info_row)

        self.subtree_edit = make_line_edit(t("settings.fields.collection_placeholder"))
        form.addRow(make_field_label(t("settings.fields.collection")), self.subtree_edit)

        ws_row = QHBoxLayout()
        ws_row.setContentsMargins(0, 0, 0, 0)
        ws_row.setSpacing(8)
        self.workspace_edit = make_line_edit()
        browse_btn = make_action_button(t("common.browse"), kind="secondary", size="sm")
        browse_btn.clicked.connect(self._browse_workspace)
        ws_row.addWidget(self.workspace_edit, 1)
        ws_row.addWidget(browse_btn, 0)
        downloads_btn = make_icon_text_button(
            t("settings.connection.open_downloads"),
            "folder-open",
            kind="secondary",
            size="sm",
        )
        downloads_btn.setToolTip(t("settings.connection.open_downloads_tip"))
        downloads_btn.clicked.connect(self._open_downloads_folder)
        ws_row.addWidget(downloads_btn, 0)
        workspace_heading = make_section_heading(t("settings.sections.workspace"))
        workspace_heading.setContentsMargins(0, 8, 0, 0)
        form.addRow(workspace_heading)
        form.addRow(make_field_label(t("settings.fields.workspace")), ws_row)
        form.addRow("", make_caption_label(t("settings.connection.workspace_hint")))
        # "Saved to <config path>" with the config path opening the file.
        try:
            cfg_path = (
                Path(self._config.source_path)
                if self._config.source_path is not None
                else resolve_config_path(None)
            )
            self._config_path_label = make_caption_label(
                t("settings.connection.saved_to", path=tilde_path(cfg_path))
            )
            self._config_path_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextSelectableByMouse
                | Qt.TextInteractionFlag.TextSelectableByKeyboard
            )
            self._config_path_btn = make_icon_button(
                "folder-open", t("settings.connection.open_config")
            )
            self._config_path_btn.clicked.connect(lambda _checked=False: _open_path(cfg_path))
            ws_info_row = QHBoxLayout()
            ws_info_row.setContentsMargins(0, 0, 0, 0)
            ws_info_row.addWidget(self._config_path_label, 1)
            ws_info_row.addWidget(self._config_path_btn)
            form.addRow("", ws_info_row)
        except Exception:
            pass

        test_btn = make_action_button(
            t("settings.fields.test_connection"), kind="secondary", size="sm"
        )
        test_btn.clicked.connect(self._test_connection)
        self._test_btn = test_btn

        # Save/Revert live in the shared PaneFooter below the card, so every
        # Settings page exposes the same controls.
        conn_row = QHBoxLayout()
        conn_row.setContentsMargins(0, 0, 0, 0)
        conn_row.setSpacing(8)
        conn_row.addWidget(test_btn, 0)
        # Icon + verdict: a success reads as unmissable at a glance (dv-3wc).
        self._conn_icon = QLabel()
        self._conn_icon.hide()
        conn_row.addWidget(self._conn_icon, 0)
        self._conn_status = QLabel("")
        self._conn_status.setWordWrap(True)
        self._conn_status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        # The verdict's colour changes at runtime, so the widget wears a
        # token (SuccessSM / DangerSM / HintSM) rather than a painted
        # style of its own.
        self._conn_status.setObjectName("HintSM")
        conn_row.addWidget(self._conn_status, 1)
        form.addRow("", conn_row)
        # A stale verdict must not survive a URL edit.
        self.url_edit.textChanged.connect(lambda _t: self._conn_status.setText(""))
        self.url_edit.textChanged.connect(lambda _t: self._conn_icon.hide())
        self.url_edit.textChanged.connect(lambda _t: self._clear_user_info())
        self.token_edit.textChanged.connect(self._on_token_changed)
        self.subtree_edit.textChanged.connect(lambda _t: self._clear_collection_role())

        # Signed-in user (identity from GET /api/users/:me, collection
        # role by matching that identifier in the alias assignments).
        # Lives on the Connection page, directly under Test connection.
        signed_in_heading = make_section_heading(t("settings.sections.signed_in"))
        signed_in_heading.setContentsMargins(0, 8, 0, 0)
        form.addRow(signed_in_heading)
        self._user_identifier = self._make_user_value()
        form.addRow(make_field_label(t("settings.user.identifier")), self._user_identifier)
        self._user_display = self._make_user_value()
        form.addRow(make_field_label(t("settings.user.display")), self._user_display)
        self._user_super = self._make_user_value()
        form.addRow(make_field_label(t("settings.user.superuser")), self._user_super)
        self._user_affil = self._make_user_value()
        form.addRow(make_field_label(t("settings.user.affiliation")), self._user_affil)
        self._user_role = self._make_user_value()
        form.addRow(make_field_label(t("settings.user.collection_role")), self._user_role)
        self._user_status = QLabel("")
        self._user_status.setWordWrap(True)
        self._user_status.setObjectName("HintSM")
        # Single-widget rows span both form columns — the status hint
        # must run the full width instead of wrapping in the narrow
        # value column (2026-10-02 minor: the hint rendered as a
        # cramped block).
        form.addRow(self._user_status)
        # Compact card hint + a Refresh button (re-check the identity).
        self._identity_hint = make_caption_label(t("settings.user.identity_hint"))
        identity_row = QHBoxLayout()
        identity_row.setContentsMargins(0, 0, 0, 0)
        identity_row.addWidget(self._identity_hint, 1)
        self._refresh_identity_btn = make_action_button(
            t("common.refresh"), kind="secondary", size="sm"
        )
        self._refresh_identity_btn.setToolTip(t("settings.user.identity_refresh_tip"))
        self._refresh_identity_btn.clicked.connect(self._refresh_user_info)
        identity_row.addWidget(self._refresh_identity_btn)
        form.addRow("", identity_row)

        # Appearance section: a three-way segmented control (Light /
        # Dark / System). Selecting System stores "auto" (the config
        # already supports it; resolve at apply time).
        appearance_heading = make_section_heading(t("settings.sections.appearance"))
        appearance_heading.setContentsMargins(0, 8, 0, 0)
        form.addRow(appearance_heading)
        theme_label = make_field_label(t("settings.appearance.theme_label"))
        form.addRow(theme_label)
        theme_row = QHBoxLayout()
        theme_row.setContentsMargins(0, 0, 0, 0)
        theme_row.setSpacing(4)
        self._theme_buttons: dict[str, Any] = {}
        # One exclusive group: exactly one of Light/Dark/System stays checked.
        self._theme_group = QButtonGroup(self)
        self._theme_group.setExclusive(True)
        theme_mode_keys = (
            ("light", t("settings.appearance.theme_light")),
            ("dark", t("settings.appearance.theme_dark")),
            ("system", t("settings.appearance.theme_system")),
        )
        for mode, label in theme_mode_keys:
            btn = make_action_button(label, kind="secondary", size="sm")
            btn.setCheckable(True)
            if mode == "system":
                btn.setToolTip(t("settings.appearance.theme_system_tip"))
            btn.toggled.connect(lambda checked, m=mode: self._on_theme_mode_changed(m, checked))
            self._theme_group.addButton(btn)
            theme_row.addWidget(btn)
            self._theme_buttons[mode] = btn
        theme_row.addStretch(1)
        form.addRow("", theme_row)
        # Restore the stored mode from config (called from _load_from_config).
        self._apply_theme_buttons()

        # Extensions tab: optional libs + external binaries.
        # Flush tab page (card pattern): zero layout margins; the table
        # bleeds edge-to-edge while the hint/buttons below keep an inset.
        # Table is first (square top meets the tab bar) but not last
        # (square bottom meets the inset content below).
        ext_tab = QWidget()
        ext_tab.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        ext_layout = QVBoxLayout(ext_tab)
        ext_layout.setContentsMargins(0, 0, 0, 0)
        # dv-ub0: keep some air between the flush table and the hint strip.
        ext_layout.setSpacing(12)
        self.ext_table = AppTable(
            [
                t("settings.extensions.columns.package"),
                t("settings.extensions.columns.installed"),
                t("settings.extensions.columns.version"),
                t("settings.extensions.columns.size"),
                t("settings.extensions.columns.used_for"),
                t("settings.extensions.columns.action"),
            ],
            widths={0: 110, 1: 80, 2: 90, 3: 90, 4: 200, 5: 300},
            row_height=44,
            stretch_last=False,
            # NOTE: sorting stays OFF here on purpose — per-row action
            # buttons are cell *widgets*, which Qt does not move when rows
            # sort (the original dashboard-garbling bug). All item-only
            # tables sort; this one must not.
            sortable=False,
        )
        # Used-for column absorbs leftover width.
        self.ext_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        # Qt derives CELL-WIDGET geometry from the item content box whenever
        # a stylesheet is active: the app's `QTableWidget::item` rule
        # (padding 10px 12px + 1px border-bottom) shrank every action cell to
        # 13px inside a 34px row, clipping the 28px buttons to hollow slivers
        # that painted over the Used-for column (2026-10-02). Zeroing the
        # vertical padding here (12px horizontal inset kept, item text stays
        # centered at the same y) lets the cell fill the row; the row
        # separator still comes from the app rule's border-bottom.
        set_flush_table_style(self.ext_table, last=False, item_padding="0px 12px")
        # Remember the user's column widths/order across sessions. The
        # controller owns the persistence: it saves user gestures only.
        try:
            self._ext_layout = TableLayout(
                self._config.app.workspace,
                "extensions",
                self.ext_table.horizontalHeader(),
                view=self.ext_table,
            )
            # The Extensions table gained a Version column at index 2
            # (dv-bld): re-key a layout saved before that onto the new
            # shape so it still applies; entries already in the new shape
            # are left alone.
            from curation.storage import remap_table_layout_entry

            remap_table_layout_entry(
                self._config.app.workspace,
                "extensions",
                [0, 1, None, 2, 3, 4],
                default_width=90,
            )
            if self._ext_layout.restore():
                self.ext_table.disable_auto_fit()
        except Exception:
            pass
        ext_layout.addWidget(self.ext_table, 1)
        self._frozen_build = bool(getattr(sys, "frozen", False))
        self._frozen_banner: QLabel | None = None
        if self._frozen_build:
            self._frozen_banner = make_caption_label(
                t(
                    "settings.extensions.frozen_banner",
                    available=len(self.EXTENSIONS),
                    total=len(self.EXTENSIONS),
                )
            )
            ext_layout.addWidget(self._frozen_banner)
        bottom = QWidget()
        bottom_lay = QVBoxLayout(bottom)
        bottom_lay.setContentsMargins(12, 4, 12, 12)
        ext_btn_row = QHBoxLayout()
        self.ext_status = QLabel("")
        self.ext_status.setObjectName("CaptionSM")
        ext_btn_row.addWidget(self.ext_status, 1)
        refresh_ext_btn = make_action_button(
            t("settings.extensions.refresh_status"), kind="secondary"
        )
        refresh_ext_btn.setToolTip(t("settings.extensions.refresh_status"))
        refresh_ext_btn.clicked.connect(self._refresh_sizes)
        ext_btn_row.addWidget(refresh_ext_btn)
        # Shown only once the probe reports something missing (and never
        # in frozen builds, which cannot pip install).
        self._install_docs_btn = make_icon_text_button(
            t("settings.extensions.install_docs"),
            "open_external",
            kind="secondary",
        )
        self._install_docs_btn.setToolTip(t("settings.extensions.install_docs_tip"))
        self._install_docs_btn.clicked.connect(self._open_install_docs)
        self._install_docs_btn.setVisible(False)
        ext_btn_row.addWidget(self._install_docs_btn)
        self._install_all_btn = make_action_button(
            t("settings.extensions.install_all"), kind="secondary"
        )
        self._install_all_btn.clicked.connect(self._install_all)
        self._install_all_btn.setVisible(False)
        ext_btn_row.addWidget(self._install_all_btn)
        bottom_lay.addLayout(ext_btn_row)
        ext_layout.addWidget(bottom)
        tabs.addTab(connection_page, t("settings.tabs.connection"))
        self._connection_page = connection_page
        tabs.addTab(ext_tab, t("settings.tabs.libraries"))
        self._ext_tab = ext_tab

        # Help and About are settings pages now, not separate top-level
        # destinations (dv-mqts): the same panes are hosted here. Tab order
        # matches the nav rail: connection, libraries, help, about.
        from ui.about_pane import AboutPane
        from ui.help_page import HelpPane

        self._help_pane = HelpPane(self)
        self._about_pane = AboutPane(self)
        # The card header already titles the page: the hosted panes' own
        # page headings would be a second HeadlineLG on the page.
        for hosted in (self._help_pane, self._about_pane):
            for heading in hosted.findChildren(QLabel):
                if heading.objectName() == "HeadlineLG":
                    heading.setObjectName("HeadlineMD")
        help_page = QWidget()
        help_page.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        help_lay = QVBoxLayout(help_page)
        help_lay.setContentsMargins(0, 0, 0, 0)
        help_lay.addWidget(self._help_pane)
        tabs.addTab(help_page, t("settings.tabs.help"))
        self._help_page = help_page

        about_page = QWidget()
        about_page.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        about_lay = QVBoxLayout(about_page)
        about_lay.setContentsMargins(0, 0, 0, 0)
        about_lay.addWidget(self._about_pane)
        tabs.addTab(about_page, t("settings.tabs.about"))
        self._about_page = about_page

        def _sync_ext_table_height(index: int) -> None:
            """Only the visible Extensions tab claims the tall table."""
            full = index == tabs.indexOf(ext_tab)
            height = (
                getattr(self, "_ext_full_height", 0)
                if full
                else getattr(self, "_ext_compact_height", 0)
            )
            if height:
                self.ext_table.setMinimumHeight(height)
            # The scroll wrapper sizes from our sizeHint: re-query it so a
            # short page is not stuck with the tallest page's height.
            self.updateGeometry()

        tabs.currentChanged.connect(_sync_ext_table_height)
        self._sync_ext_height = _sync_ext_table_height

        # The card: a pale-blue header band over a white content surface,
        # the same shape as the "Draft response letter" card (dv-p2jr), with
        # the vertical navigation on the left (dv-mqts).
        outer.addWidget(self._build_card(tabs), 1)

        # Autosave status line in place of the old Save/Revert footer
        # (dv-l8wf): fields persist debounced on change and immediately
        # on finish-editing; the theme switch persists at once. The line
        # only reports the last save / validation state (no hairline,
        # dv-df8s spirit). Review configuration keeps its PaneFooter.
        self._save_status = QLabel("")
        self._save_status.setWordWrap(True)
        self._save_status.setObjectName("CaptionSM")
        self._save_status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        outer.addWidget(self._save_status)
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setSingleShot(True)
        self._autosave_timer.setInterval(400)
        self._autosave_timer.timeout.connect(self._flush_autosave)

        for _edit in (self.url_edit, self.token_edit, self.subtree_edit, self.workspace_edit):
            _edit.textChanged.connect(lambda _t: self._schedule_autosave())
            _edit.editingFinished.connect(self._flush_autosave)
        self.preset_combo.currentTextChanged.connect(lambda _t: self._schedule_autosave())

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(outer)

        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)
        self._tool_paths: dict[str, str] = {}
        self._shell_worker: _ShellWorker | None = None
        self._size_worker: _SizeWorker | None = None
        self._probe_worker: _ProbeWorker | None = None
        # Package version probing falls back to importing libraries in a
        # frozen build, which takes >1s on first open. Cache the result and
        # compute it off the GUI thread (dv-sfkb).
        self._ext_probe_cache: dict[str, tuple[bool | None, str, str]] = {}
        # Package-size cache: os.walk per package is seconds-slow, so sizes
        # are computed once per pane lifetime; Refresh re-walks on demand.
        # First paint shows "…" and fills in from a background worker so the
        # GUI thread never blocks on importlib.metadata + os.walk.
        self._size_cache: dict[str, str] = {}
        # Build the widgets now, but defer the slow first fill (package
        # metadata + the size walk) so opening Settings is not blocked
        # (2026-11-24). The size worker already runs off the GUI thread;
        # this only moves its start past the first paint.
        self.reload()
        try:
            selectable_labels(self)
            enable_table_copy(self.ext_table)
        except Exception:
            pass
        QTimer.singleShot(0, self._start_size_worker)
        QTimer.singleShot(0, self._start_probe_worker)

    def _build_card(self, tabs: QTabWidget) -> QFrame:
        """Build the settings card: pale-blue header, nav column, page host (dv-p2jr)."""
        card, body, title_lbl, header = make_card(t("settings.title"))
        self._card = card
        # The page heading contract: one HeadlineLG label per page.
        title_lbl.setObjectName("HeadlineLG")
        top = card.findChild(QFrame, "CardTopBar")
        if top is not None:
            # The band wears the shared tint role, not a raw hex, and stays
            # in step with a live theme switch.
            set_sheet(
                top,
                "band",
                "SURFACE_TINT",
                "BORDER_SUBTLE",
                selector="QFrame#CardTopBar",
                edge="bottom",
            )
        subtitle = QLabel(t("settings.subtitle"))
        subtitle.setObjectName("CaptionSM")
        header.addWidget(subtitle)
        header.addStretch(1)

        nav = make_list(flush=True, last=False)
        nav.setObjectName("SettingsNav")
        nav.setFixedWidth(200)
        # Fill the card body's height: the column runs to the footer, not just
        # past its five entries (dv-ykfs). A scroll bar appears only when the
        # window is too short to fit them.
        nav.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        nav.setMinimumHeight(0)
        nav.setCursor(Qt.CursorShape.PointingHandCursor)
        self._nav = nav
        # Nav keys: connection / libraries / help / about. Legacy aliases
        # (general/extensions/diagnostics) map onto them.
        self._nav_keys = ["connection", "libraries", "help", "about"]
        for key, text in (
            ("connection", t("settings.tabs.connection")),
            ("libraries", t("settings.tabs.libraries")),
            ("help", t("settings.tabs.help")),
            ("about", t("settings.tabs.about")),
        ):
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, key)
            nav.addItem(item)
        nav.currentRowChanged.connect(self._on_nav_row_changed)
        nav.setCurrentRow(0)

        columns = QHBoxLayout()
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(12)
        columns.addWidget(nav, 0)
        columns.addWidget(tabs, 1)
        body.addLayout(columns)
        return card

    # Legacy nav keys from earlier builds, mapped onto the current pages.
    _NAV_ALIASES: ClassVar[dict[str, str]] = {
        "general": "connection",
        "extensions": "libraries",
        "diagnostics": "connection",
    }

    def select_page(self, key: str) -> None:
        """Show one settings page by key (connection/libraries/help/about)."""
        keys = getattr(self, "_nav_keys", [])
        if key not in keys:
            key = self._NAV_ALIASES.get(key, "connection")
        row = keys.index(key)
        if self._nav.currentRow() != row:
            self._nav.setCurrentRow(row)
        page = self._page_for(key)
        if page is not None:
            self._tabs.setCurrentWidget(page)

    def _page_for(self, key: str) -> QWidget | None:
        """Return the page widget for one navigation key."""
        key = self._NAV_ALIASES.get(key, key)
        return {
            "connection": self._tabs.widget(0),
            "libraries": getattr(self, "_ext_tab", None),
            "help": getattr(self, "_help_page", None),
            "about": getattr(self, "_about_page", None),
        }.get(key)

    def _on_nav_row_changed(self, row: int) -> None:
        """Swap the page when the vertical navigation moves."""
        keys = getattr(self, "_nav_keys", [])
        if 0 <= row < len(keys):
            page = self._page_for(keys[row])
            if page is not None:
                self._tabs.setCurrentWidget(page)

    def showEvent(self, event: QShowEvent) -> None:
        """Re-apply the Extensions height once the pane is actually laid out."""
        super().showEvent(event)
        sync = getattr(self, "_sync_ext_height", None)
        if sync is not None:
            sync(self._tabs.currentIndex())

    def _start_probe_worker(self) -> None:
        """Resolve installed states/versions off the GUI thread (dv-sfkb)."""
        if self._probe_worker is not None and self._probe_worker.isRunning():
            return

        def _work() -> dict[str, tuple[bool | None, str, str]]:
            return {
                pip_name: self._probe_extension(pip_name, import_name)
                for pip_name, import_name, _desc in self.EXTENSIONS
            }

        worker = _ProbeWorker(_work, self)
        worker.done.connect(self._on_probe_done)
        worker.finished.connect(self._clear_probe_worker)
        worker.finished.connect(worker.deleteLater)
        self._probe_worker = worker
        worker.start()

    #: Import name to distribution name, where they differ (dv-lo3l).
    _DIST_OVERRIDES: ClassVar[dict[str, str]] = {
        "PIL": "Pillow",
        "hush": "hush-scan",
        "pyreadstat": "pyreadstat",
        "netCDF4": "netCDF4",
        "h5py": "h5py",
        "tifffile": "tifffile",
        "pypdf": "pypdf",
        "lxml": "lxml",
        "openpyxl": "openpyxl",
        "chardet": "chardet",
        "piigex": "piigex",
    }

    #: Consequence copy per package (pip name -> catalogue key). The keys
    #: are string constants so the catalogue's orphan check sees them.
    _EXT_CONSEQUENCE_KEYS: ClassVar[dict[str, str]] = {
        "pyreadstat": "settings.extensions.consequence_pyreadstat",
        "netCDF4": "settings.extensions.consequence_netcdf4",
        "h5py": "settings.extensions.consequence_h5py",
        "tifffile": "settings.extensions.consequence_tifffile",
        "Pillow": "settings.extensions.consequence_pillow",
        "pypdf": "settings.extensions.consequence_pypdf",
        "lxml": "settings.extensions.consequence_lxml",
        "openpyxl": "settings.extensions.consequence_openpyxl",
        "chardet": "settings.extensions.consequence_chardet",
        "piigex": "settings.extensions.consequence_piigex",
        "hush-scan": "settings.extensions.consequence_hush",
    }

    @staticmethod
    def _probe_extension(pip_name: str, import_name: str) -> tuple[bool | None, str, str]:
        """Resolve (installed, version, state tooltip) for one extension.

        The distribution name is tried first, then the import name; a module
        that is importable but ships no metadata reports its ``__version__``
        instead of a dash, so an installed package never looks versionless
        (dv-lo3l).
        """
        candidates = [pip_name]
        override = SettingsPane._DIST_OVERRIDES.get(import_name)
        if override and override not in candidates:
            candidates.append(override)
        if import_name not in candidates:
            candidates.append(import_name)
        for name in candidates:
            try:
                return (
                    True,
                    str(importlib.metadata.version(name)),
                    t("settings.extensions.installed_lower"),
                )
            except importlib.metadata.PackageNotFoundError:
                continue
            except Exception:
                continue
        try:
            module = __import__(import_name)
        except ImportError:
            return False, "—", t("settings.extensions.not_installed")
        except Exception:
            return None, "?", "?"
        version = str(getattr(module, "__version__", "") or "").strip()
        return True, version or "—", t("settings.extensions.installed_lower")

    def _on_probe_done(self, result: dict[str, Any]) -> None:
        if not isinstance(result, dict):
            return
        self._ext_probe_cache.update(result)
        self._refresh_extensions()

    def _clear_probe_worker(self) -> None:
        self._probe_worker = None

    def _start_size_worker(self, *, force: bool = False) -> None:
        """Compute package sizes off the GUI thread; patch rows when done."""
        if self._size_worker is not None and self._size_worker.isRunning():
            return
        # The first fill already ran at construction; a refresh re-walks.
        if getattr(self, "_sizes_started", False) and not force:
            return
        self._sizes_started = True
        rows = list(self.EXTENSIONS)

        # The scan is interruptible: the process may need to stop it
        # (quit, a probe's exit), and walking every package takes
        # seconds.
        holder: list[_SizeWorker] = []

        def _work() -> dict[str, str]:
            out: dict[str, str] = {}
            worker = holder[0] if holder else None
            for pip_name, import_name, _desc in rows:
                if worker is not None and worker.isInterruptionRequested():
                    break
                out[import_name or pip_name] = SettingsPane._package_size(pip_name, import_name)
            return out

        def _done(sizes: dict[str, str]) -> None:
            self._size_cache.update(sizes)
            try:
                self._apply_size_cache()
            except Exception:
                pass

        worker = _SizeWorker(_work, self)
        holder.append(worker)
        worker.done.connect(_done)
        worker.finished.connect(self._clear_size_worker)
        worker.finished.connect(worker.deleteLater)
        self._size_worker = worker
        worker.start()

    def _clear_size_worker(self) -> None:
        self._size_worker = None

    def _apply_size_cache(self) -> None:
        """Write cached sizes into the extensions table Size column (index 3)."""
        for row, (pip_name, import_name, _desc) in enumerate(self.EXTENSIONS):
            key = import_name or pip_name
            size = self._size_cache.get(key)
            if size:
                item = self.ext_table.item(row, 3)
                if item is None:
                    item = QTableWidgetItem(size)
                    self.ext_table.setItem(row, 3, item)
                else:
                    item.setText(size)

    def _ext_known_missing(self) -> int:
        """Count extensions whose probe finished with installed=False."""
        missing = 0
        for pip_name, _import_name, _desc in self.EXTENSIONS:
            entry = self._ext_probe_cache.get(pip_name)
            if entry is not None and entry[0] is False:
                missing += 1
        return missing

    def _ext_missing(self) -> bool:
        """Return True when any extension is known to be missing (probe done)."""
        for pip_name, _import_name, _desc in self.EXTENSIONS:
            entry = self._ext_probe_cache.get(pip_name)
            if entry is not None and entry[0] is False:
                return True
        return False

    def _token_storage_caption(self) -> str:
        """Return the caption explaining where the token is stored."""
        source = getattr(getattr(self._config, "dataverse", None), "api_token_source", "config")
        if source == "keyring":
            return t("settings.connection.token_storage_keyring")
        if source == "env":
            return t("settings.connection.token_storage_env")
        return t("settings.connection.token_storage_config")

    def _open_token_help(self) -> None:
        """Open the Configure-instance docs in the system browser."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from ui.links import DOCS_URL

        QDesktopServices.openUrl(QUrl.fromUserInput(DOCS_URL + "how-to/configure-instance"))

    def sizeHint(self) -> QSize:
        """Size to the current page, not the tallest tab.

        A QStackedWidget reports the maximum page hint, which forced a
        page-wide scrollbar on every page once the Connection page grew
        (dv-9a40). QAbstractScrollArea reads this hint to decide whether
        to scroll, so report current page + chrome instead.
        """
        hint = super().sizeHint()
        tabs = getattr(self, "_tabs", None)
        if tabs is None:
            return hint
        try:
            heights = [tabs.widget(i).sizeHint().height() for i in range(tabs.count())]
            if not heights:
                return hint
            chrome = hint.height() - max(heights)
            current = tabs.currentIndex()
            if 0 <= current < len(heights):
                hint.setHeight(max(chrome + heights[current], 0))
        except Exception:
            return hint
        return hint

    def reload(self) -> None:
        """Re-read config + extension state (called each time the pane opens)."""
        self._load_from_config()
        self._refresh_extensions()
        self._refresh_user_info()

    def _refresh_sizes(self) -> None:
        """Clear the size cache and re-walk installed packages on demand."""
        self._size_cache = {}
        self._refresh_extensions()
        self._start_size_worker(force=True)

    def _load_from_config(self) -> None:
        self._loading = True
        try:
            self.preset_combo.setCurrentText(self._config.preset_label())
            self.url_edit.setText(self._config.dataverse.base_url)
            self.token_edit.setText(self._config.dataverse.api_token)
            collection = getattr(self._config.dataverse, "collection", "") or getattr(
                self._config.dataverse, "subtree", ""
            )
            self.subtree_edit.setText(collection)
            self.workspace_edit.setText(str(self._config.app.workspace))
            self._tool_paths = {
                "tesseract": self._config.app.tesseract or "",
                "exiftool": self._config.app.exiftool or "",
            }
            # Restore the segmented theme control from the config's mode.
            self._apply_theme_buttons()
            self._on_preset_changed(self.preset_combo.currentText())
        finally:
            self._loading = False
        self._baseline = self._snapshot()
        self._dirty = False
        try:
            self._autosave_timer.stop()
        except Exception:
            pass
        self._set_save_status("")

    def _snapshot(self) -> dict[str, str]:
        """Return the persisted values in the form `persist()` writes them."""
        return {
            "url": self.url_edit.text().strip().rstrip("/"),
            "token": self.token_edit.text().strip(),
            "collection": self.subtree_edit.text().strip(),
            "workspace": self.workspace_edit.text().strip(),
            "tesseract": (self._tool_paths or {}).get("tesseract", "").strip(),
            "exiftool": (self._tool_paths or {}).get("exiftool", "").strip(),
            "theme_mode": self._selected_theme_mode(),
        }

    # -- autosave (dv-l8wf) ---------------------------------------------------
    # Fields persist debounced on change and immediately on
    # finish-editing; the baseline snapshot still decides "changed"
    # (and whether the credential store can be skipped on save).

    def _set_save_status(self, text: str) -> None:
        try:
            self._save_status.setText(text or "")
        except Exception:
            pass

    def _schedule_autosave(self) -> None:
        if self._loading:
            return
        self._dirty = self._snapshot() != self._baseline
        try:
            self._autosave_timer.start()
        except Exception:
            pass

    def _flush_autosave(self) -> None:
        try:
            self._autosave_timer.stop()
        except Exception:
            pass
        if self._loading:
            return
        self._dirty = self._snapshot() != self._baseline
        if self._dirty:
            self.persist()

    def _refresh_dirty(self) -> None:
        """Kept for internal callers: an edit happened, so autosave it."""
        self._schedule_autosave()

    def has_unsaved_changes(self) -> bool:
        """Report whether field values differ from the saved baseline.

        Pure: never flushes or writes disk. A pending debounced edit
        counts as unsaved until the autosave (or confirm_leave) persists it.
        """
        return self._snapshot() != self._baseline

    def confirm_leave(self, parent: QWidget | None = None) -> bool:
        """Flush the autosave; navigation proceeds unless validation fails.

        With autosave there is nothing to discard and nothing to ask:
        the only block is an invalid field (bad base URL), which keeps
        the curator here to fix it — the same validation as persist().
        """
        self._dirty = self._snapshot() != self._baseline
        if not self._dirty:
            return True
        return self.persist(warn_invalid=True)

    def _on_preset_changed(self, label: str) -> None:
        preset_url = ""
        preset_collection: str | None = None
        for preset_label, url in all_preset_entries():
            if preset_label == label:
                preset_url = url
                break
        if preset_url:
            try:
                from curation.config import load_user_presets

                saved = load_user_presets()
                if label in saved:
                    preset_collection = saved[label].collection
            except Exception:
                preset_collection = None
            self.url_edit.setText(preset_url)
            if preset_collection is not None:
                self.subtree_edit.setText(preset_collection)

    def _on_url_custom_changed(self, _t: str) -> None:
        """Show the "Save as preset" button only for a non-preset URL."""
        url = self.url_edit.text().strip()
        known = {u.rstrip("/") for _label, u in all_preset_entries() if u}
        self._url_custom_save_btn.setVisible(bool(url) and url.rstrip("/") not in known)

    def _save_url_as_preset(self) -> None:
        """Offer to name and save the custom Base URL as a preset."""
        url = self.url_edit.text().strip()
        if not url:
            return
        try:
            normalised = normalise_base_url(url)
        except ValueError:
            return
        name, ok = QInputDialog.getText(
            self,
            t("settings.presets.name_prompt"),
            t("settings.presets.name_prompt"),
        )
        if not ok or not name.strip():
            return
        name = name.strip()
        collection = self.subtree_edit.text().strip()
        try:
            save_user_preset(name, normalised, collection=collection)
        except ValueError:
            return
        # Keep the pane's in-memory config in step, or the next autosave
        # (which serialises self._config) would drop the new preset again.
        try:
            from curation.config import UserPreset

            self._config.user_presets[name] = UserPreset(base_url=normalised, collection=collection)
        except Exception:
            pass
        # Refresh the preset combo so the new entry appears and is selected.
        try:
            if self.preset_combo.findText(name) < 0:
                self.preset_combo.addItem(name)
            self.preset_combo.setCurrentText(name)
            self._url_custom_save_btn.setVisible(False)
        except Exception:
            pass

    def _browse_workspace(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, t("settings.extensions.choose_workspace"))
        if not chosen:
            return
        target = Path(chosen)
        source = Path(self._config.app.workspace)
        try:
            same = target.resolve() == source.resolve()
        except OSError:
            same = target == source
        if not same:
            outcome = ask_workspace_change(self, source, target)
            if not outcome.changed:
                return
        self.workspace_edit.setText(chosen)

    def _on_toggle_token_visibility(self, shown: bool) -> None:
        self.token_edit.setEchoMode(
            QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password
        )
        tip = t("settings.connection.hide_token" if shown else "settings.connection.show_token")
        self._token_toggle.setToolTip(tip)

    def _open_downloads_folder(self) -> None:
        """Open the staged-downloads folder in the OS file manager."""
        try:
            base = Path(
                self.workspace_edit.text().strip()
                or Path.home() / "Documents" / "curation-workspace"
            )
            target = base / "downloads"
            target.mkdir(parents=True, exist_ok=True)
        except Exception:
            return
        _open_path(target)

    # External binaries shown as table rows (not pip packages)
    TOOLS: ClassVar[list[tuple[str, str, str]]] = [
        (
            "tesseract",
            t("settings.extensions.tool_tesseract"),
            t("settings.extensions.tool_tesseract_desc"),
        ),
        (
            "exiftool",
            t("settings.extensions.tool_exiftool"),
            t("settings.extensions.tool_exiftool_desc"),
        ),
    ]

    @staticmethod
    def _detect_tool(key: str, configured: str) -> str:
        """Resolve a binary path — configured path wins, else PATH lookup ('' if missing)."""
        import shutil

        candidates: list[str] = []
        if (configured or "").strip():
            candidates.append(configured.strip())
        candidates.append(key)
        if sys.platform.startswith("win"):
            candidates.append(f"{key}.exe")
        for candidate in candidates:
            try:
                if Path(candidate).is_file():
                    return str(Path(candidate))
                found = shutil.which(candidate)
                if found:
                    return found
            except Exception:
                continue
        return ""

    @staticmethod
    def _humanize_bytes(total: int) -> str:
        from ui.widgets import human_size

        return human_size(total)

    @staticmethod
    def _package_size(pip_name: str, import_name: str = "") -> str:  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
        """Installed size of a distribution (humanized) or '—'.

        Fast path first: sum the dist RECORD via importlib.metadata (no
        import, no package __init__ side effects). Falls back to locating
        the top-level module with find_spec (still no import) and walking
        only that subtree. Never imports the target package — importing
        scipy/pandas just to stat files froze the Settings tab.
        """
        import_name = import_name or pip_name
        try:
            files = importlib.metadata.files(pip_name)
        except Exception:
            files = None
        if files:
            try:
                total = 0
                for f in files:
                    try:
                        loc = f.locate()
                    except Exception:
                        continue
                    try:
                        path = Path(str(loc))
                        if path.is_file():
                            total += path.stat().st_size
                    except Exception:
                        continue
                if total:
                    return SettingsPane._humanize_bytes(total)
            except Exception:
                pass
        try:
            import importlib.util as _util
            import os as _os

            spec = _util.find_spec(import_name)
            roots: list[Path] = []
            if spec is not None:
                try:
                    locations = list(getattr(spec, "submodule_search_locations", None) or [])
                except Exception:
                    locations = []
                if locations:
                    roots.extend(Path(p) for p in locations)
                elif getattr(spec, "origin", None):
                    origin = Path(str(spec.origin))
                    roots.append(origin.parent if origin.name == "__init__.py" else origin)
            total = 0
            for root in roots:
                try:
                    if root.is_file():
                        total += root.stat().st_size
                    elif root.is_dir():
                        for dirpath, _dirnames, filenames in _os.walk(root):
                            for name in filenames:
                                try:
                                    total += (root.__class__(dirpath) / name).stat().st_size
                                except Exception:
                                    continue
                except Exception:
                    continue
            if total:
                return SettingsPane._humanize_bytes(total)
        except Exception:
            pass
        return "—"

    def _update_install_buttons(self) -> None:
        """Show Install-all / Install-docs only when something is missing.

        Frozen builds cannot pip install, so both stay hidden there; the
        banner already says so.
        """
        missing = self._ext_missing()
        frozen = bool(getattr(sys, "frozen", False))
        show = missing and not frozen
        for name in ("_install_all_btn", "_install_docs_btn"):
            btn = getattr(self, name, None)
            if btn is not None:
                btn.setVisible(show)
        banner = getattr(self, "_frozen_banner", None)
        if banner is not None:
            total = len(self.EXTENSIONS)
            available = total - self._ext_known_missing()
            banner.setText(t("settings.extensions.frozen_banner", available=available, total=total))

    def _open_install_docs(self) -> None:
        """Open the troubleshooting page (installing the optional libraries)."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        from ui.links import DOCS_URL

        try:
            QDesktopServices.openUrl(QUrl(f"{DOCS_URL}troubleshooting/"))
        except Exception:
            pass

    def _refresh_extensions(self) -> None:  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
        from ui.icons import set_item_icon

        frozen = bool(getattr(sys, "frozen", False))
        self._update_install_buttons()
        # Hide the cells being replaced before repopulating: Qt only
        # deleteLater()s the old cell widgets, so without this they keep
        # painting at their stale geometry until the next event-loop turn —
        # ghost button copies over the Used-for column in any capture (or
        # one-frame flash) taken between the replacement and that turn.
        for _r in range(self.ext_table.rowCount()):
            _old = self.ext_table.cellWidget(_r, 5)
            if _old is not None:
                _old.hide()
        self.ext_table.setRowCount(len(self.EXTENSIONS))
        for row, (pip_name, import_name, desc) in enumerate(self.EXTENSIONS):
            self.ext_table.setItem(row, 0, QTableWidgetItem(pip_name))

            # The probe worker owns the slow metadata/import work; until it
            # answers, show a quiet placeholder instead of blocking the UI.
            is_installed, version_text, state_tip = self._ext_probe_cache.get(
                pip_name, (None, "…", "…")
            )
            # Installed column: icon only (check / X / minus); words live in
            # the tooltip/accessible text so the state isn't colour-only.
            inst_item = QTableWidgetItem("")
            if is_installed is False:
                inst_item.setForeground(QColor(role("TEXT_DANGER")))
            elif is_installed:
                inst_item.setForeground(QColor(role("ACCENT_PRIMARY")))
            try:
                if is_installed is False:
                    set_item_icon(inst_item, "x", color="STATE_ERROR_GRAPHIC")
                elif is_installed:
                    set_item_icon(inst_item, "check", color="ACCENT_PRIMARY")
                else:
                    set_item_icon(inst_item, "minus", color="TEXT_ON_TINT")
            except Exception:
                pass
            inst_item.setToolTip(state_tip)
            self.ext_table.setItem(row, 1, inst_item)
            self.ext_table.setItem(row, 2, QTableWidgetItem(version_text))
            # Sizes come from the background _SizeWorker — never walk here
            # (importlib.metadata + os.walk on the GUI thread froze Settings).
            size_key = import_name or pip_name
            cached = self._size_cache.get(size_key, "…")
            self.ext_table.setItem(row, 3, QTableWidgetItem(cached if is_installed else "—"))
            used_for_text = desc
            if is_installed is False:
                consequence_key = self._EXT_CONSEQUENCE_KEYS.get(pip_name)
                if consequence_key is not None:
                    used_for_text = t(consequence_key)
            self.ext_table.setItem(row, 4, QTableWidgetItem(used_for_text))
            if frozen:
                # Read-only view in frozen builds: no install affordances.
                self.ext_table.setCellWidget(row, 5, QWidget())
                self.ext_table.setRowHeight(row, 44)
                continue
            # Action cell: padded container so buttons never clip ("mangled" text fix)
            cell = QWidget()
            cell.setObjectName("ExtActionCell")
            cell.setStyleSheet(transparent_surface_qss("ExtActionCell"))
            # Preferred width covers Reinstall+Uninstall + cell margins;
            # without it Qt lays the cell out at col minus item padding,
            # clipping the buttons symmetrically (dv-dm3).
            cell.setMinimumWidth(168)
            cell_lay = QHBoxLayout(cell)
            cell_lay.setContentsMargins(6, 6, 6, 6)
            cell_lay.setSpacing(6)
            install_label = (
                t("settings.extensions.reinstall")
                if is_installed
                else t("settings.extensions.install")
            )
            install_btn = make_icon_text_button(
                install_label,
                "rotate-ccw" if is_installed else "plus",
                kind="cell",
                size="sm",
            )
            install_btn.clicked.connect(lambda _checked, n=pip_name: self._install_package(n))
            uninstall_btn = make_action_button(
                t("settings.extensions.uninstall"), kind="cell", size="sm"
            )
            uninstall_btn.setEnabled(bool(is_installed))
            uninstall_btn.clicked.connect(lambda _checked, n=pip_name: self._uninstall_package(n))
            # Buttons keep their sizeHint width: a layout-driven shrink
            # clips their labels symmetrically (see dv-dm3).
            install_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            uninstall_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            cell_lay.addWidget(install_btn)
            cell_lay.addWidget(uninstall_btn)
            cell_lay.addStretch()
            self.ext_table.setCellWidget(row, 5, cell)
            self.ext_table.setRowHeight(row, 44)
        # External binaries as table rows (same columns, Browse… action)
        base_row = len(self.EXTENSIONS)
        self.ext_table.setRowCount(base_row + len(self.TOOLS))
        for offset, (key, label, desc) in enumerate(self.TOOLS):
            row = base_row + offset
            configured = (self._tool_paths or {}).get(key, "")
            resolved = self._detect_tool(key, configured)
            self.ext_table.setItem(row, 0, QTableWidgetItem(label))
            status_item = QTableWidgetItem("")
            status_item.setForeground(QColor(role("ACCENT_PRIMARY" if resolved else "TEXT_DANGER")))
            try:
                set_item_icon(
                    status_item,
                    "check" if resolved else "x",
                    color="ACCENT_PRIMARY" if resolved else "STATE_ERROR_GRAPHIC",
                )
            except Exception:
                pass
            tip = (
                f"{t('settings.extensions.installed_lower')}: {resolved}"
                if resolved
                else f"{t('settings.extensions.not_installed')}\n"
                + (
                    t("settings.extensions.configured", configured=configured)
                    if configured
                    else t("settings.extensions.add_path_tip")
                )
            )
            if not resolved:
                consequence_key = (
                    "settings.extensions.consequence_tesseract"
                    if key == "tesseract"
                    else "settings.extensions.consequence_exiftool"
                )
                tip = f"{tip}\n{t(consequence_key)}"
            status_item.setToolTip(tip)
            self.ext_table.setItem(row, 1, status_item)
            # Version: external binaries have no package version.
            self.ext_table.setItem(row, 2, QTableWidgetItem("—"))
            if resolved:
                try:
                    _size = Path(resolved).stat().st_size
                    tool_size = self._humanize_bytes(_size)
                except Exception:
                    tool_size = "—"
            else:
                tool_size = "—"
            self.ext_table.setItem(row, 3, QTableWidgetItem(tool_size))
            self.ext_table.setItem(row, 4, QTableWidgetItem(desc))
            tool_cell = QWidget()
            tool_cell.setObjectName("ToolActionCell")
            tool_cell.setStyleSheet(transparent_surface_qss("ToolActionCell"))
            tool_cell.setMinimumWidth(168)
            tool_lay = QHBoxLayout(tool_cell)
            tool_lay.setContentsMargins(6, 6, 6, 6)
            tool_lay.setSpacing(6)
            browse_btn = make_action_button(
                t("settings.extensions.locate_button"), kind="cell", size="sm"
            )
            browse_btn.setToolTip(t("settings.extensions.locate_tip", label=label))
            browse_btn.clicked.connect(lambda _checked, k=key: self._browse_tool(k))
            browse_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            tool_lay.addWidget(browse_btn)
            tool_lay.addStretch()
            self.ext_table.setCellWidget(row, 5, tool_cell)
            self.ext_table.setRowHeight(row, 44)
        # Content-width columns (Used-for stays Stretch); no-op when a
        # saved view was restored or the user already resized. The action
        # column's cell forces a 168px preferred width via sizeHint, so
        # the fit never shrinks it below Reinstall+Uninstall.
        self.ext_table.fit_columns_to_content()
        # dv-ub0: no row is clipped when the Extensions tab is open, but its
        # content height must not dictate the pane's height on General —
        # that forced a page scrollbar and a blank strip (2026-11-25).
        try:
            header_h = self.ext_table.horizontalHeader().height() or 30
            self._ext_full_height = header_h + self.ext_table.rowCount() * 44 + 2
            self._ext_compact_height = header_h + 2 * 44
            # The heights are known only now, so re-run the tab sync: the
            # currentChanged handler fired before they existed (dv-lo3l).
            sync = getattr(self, "_sync_ext_height", None)
            if sync is not None:
                sync(self._tabs.currentIndex())
            else:
                self.ext_table.setMinimumHeight(
                    self._ext_full_height
                    if self._tabs.currentIndex() == self._tabs.indexOf(self._ext_tab)
                    else self._ext_compact_height
                )
        except Exception:
            pass

    def _browse_tool(self, key: str) -> None:
        from PySide6.QtWidgets import QFileDialog as _QFileDialog

        current = (self._tool_paths or {}).get(key, "")
        chosen, _ = _QFileDialog.getOpenFileName(
            self,
            t("settings.extensions.locate_title", key=key),
            current or str(Path.home()),
        )
        if chosen:
            if self._tool_paths is None:
                self._tool_paths = {}
            self._tool_paths[key] = chosen
            self._refresh_extensions()
            self._flush_autosave()

    def _run_shell(self, func: Callable[[], tuple[bool, str, str]], status: str) -> None:
        """Run one blocking `func() -> (ok, title, message)` off the GUI thread."""
        if self._shell_worker is not None and self._shell_worker.isRunning():
            self.ext_status.setText(t("settings.extensions.busy"))
            return
        self.ext_status.setText(status)
        worker = _ShellWorker(func, self)
        self._shell_worker = worker
        worker.done.connect(self._on_shell_done)
        # Clear the ref only after the thread has fully finished — `done`
        # fires before termination, so clearing there let a second worker
        # start while the first was still winding down.
        worker.finished.connect(self._on_shell_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_shell_finished(self) -> None:
        self._shell_worker = None

    def _on_shell_done(self, ok: bool, title: str, message: str) -> None:
        self.ext_status.setText(message.splitlines()[0] if message else "")
        try:
            self._test_btn.setEnabled(True)
        except Exception:
            pass
        if ok:
            show_info(self, title, message)
        else:
            show_critical(self, title, message)
        # A install/uninstall changes what is importable: re-probe so the
        # Version column and the Installed glyph follow (dv-lo3l).
        self._ext_probe_cache.clear()
        self._refresh_extensions()
        QTimer.singleShot(0, self._start_probe_worker)

    @staticmethod
    def _pip_run(args: list[str], pip_name: str, verb: str) -> tuple[bool, str, str]:
        result = subprocess.run(
            [sys.executable, "-m", "pip", *args],
            capture_output=True,
            text=True,
            timeout=600,
        )
        if result.returncode == 0:
            return (
                True,
                t("settings.extensions.dialog_title"),
                t(
                    "settings.extensions.pip_success",
                    package=pip_name,
                    verb=verb,
                ),
            )
        return (
            False,
            t("settings.extensions.dialog_title"),
            t(
                "settings.extensions.pip_failed",
                args=" ".join(args),
                stderr=result.stderr[:2000],
            ),
        )

    def _install_package(self, pip_name: str) -> None:
        # Run pip in a way that works in dev; frozen exe cannot pip install into bundle
        if getattr(sys, "frozen", False):
            show_warning(
                self,
                t("settings.extensions.dialog_title"),
                t("settings.extensions.install_frozen", package=pip_name),
            )
            self.ext_status.setText(t("settings.extensions.install_frozen_status"))
            return
        self._run_shell(
            lambda: self._pip_run(["install", pip_name], pip_name, "installed"),
            t("settings.extensions.installing_status", package=pip_name),
        )

    def _uninstall_package(self, pip_name: str) -> None:
        if getattr(sys, "frozen", False):
            show_warning(
                self,
                t("settings.extensions.dialog_title"),
                t("settings.extensions.uninstall_frozen", package=pip_name),
            )
            self.ext_status.setText(t("settings.extensions.uninstall_frozen_status"))
            return
        # Removing a package changes what the app can do, and the
        # extension may be the one an optional check depends on. Ask
        # first; the dialog's safe answer is No.
        if not confirm(
            self,
            t("settings.extensions.uninstall_confirm_title", package=pip_name),
            t("settings.extensions.uninstall_confirm_body"),
            confirm_label=t("settings.extensions.uninstall_confirm_yes"),
        ):
            return
        self._run_shell(
            lambda: self._pip_run(["uninstall", "-y", pip_name], pip_name, "uninstalled"),
            t("settings.extensions.uninstalling_status", package=pip_name),
        )

    def _install_all(self) -> None:
        missing = []
        for pip_name, import_name, _ in self.EXTENSIONS:
            try:
                importlib.metadata.version(pip_name)
            except Exception:
                try:
                    __import__(import_name)
                except ImportError:
                    missing.append(pip_name)
        if not missing:
            show_info(
                self,
                t("settings.extensions.dialog_title"),
                t("settings.extensions.all_installed"),
            )
            return
        if getattr(sys, "frozen", False):
            show_warning(
                self,
                t("settings.extensions.dialog_title"),
                t(
                    "settings.extensions.bulk_frozen",
                    packages=" ".join(missing),
                ),
            )
            return
        self._run_shell(
            lambda: self._pip_run(["install", *missing], ", ".join(missing), "installed"),
            t(
                "settings.extensions.installing_status",
                package=", ".join(missing),
            ),
        )

    @staticmethod
    def _make_user_value() -> QLabel:
        """Read-only identity field (selectable, muted until resolved).

        The unfetched state is a NAMED one ("Not checked yet", then
        "Checking…"/"No user returned"/"Not set" — 2026-10-02 P2), never
        a bare "—".
        """
        lbl = QLabel(t("settings.user.not_checked"))
        lbl.setWordWrap(True)
        # Expanding, so the form's field column gives the value its full
        # width: a Preferred label stayed at the width of "Checking…" and a
        # long affiliation wrapped inside it and clipped (the one-line row
        # height does not follow heightForWidth).
        lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lbl.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        lbl.setObjectName("BodySM")
        return lbl

    def _clear_collection_role(self) -> None:
        """Blank only the collection-role row (alias edits stale it alone)."""
        try:
            if getattr(self, "_user_role", None) is not None:
                self._user_role.setText(t("settings.user.not_checked"))
        except Exception:
            pass

    def _set_collection_role(
        self, roles: list[Any] | None, alias: str = "", checked: bool = True
    ) -> None:
        """Render the caller's role(s) on the alias collection.

        roles None = could not determine (denied/network/empty alias);
        [] = no direct role assignment; otherwise the joined role names.
        checked=False = the identity pass never ran (no URL/token yet), so
        the row keeps its named unfetched state instead of implying a
        failed check.
        """
        try:
            if roles is None:
                self._user_role.setObjectName("BodySM")
                if not checked:
                    self._user_role.setText(t("settings.user.not_checked"))
                    tip = t("settings.user.tip_enter_credentials")
                elif (alias or "").strip():
                    self._user_role.setText(t("settings.user.couldnt_check"))
                    tip = t("settings.user.tip_role_unknown")
                else:
                    self._user_role.setText(t("settings.user.not_checked"))
                    tip = t("settings.user.tip_enter_alias")
            elif not roles:
                self._user_role.setObjectName("BodySM")
                self._user_role.setText(
                    t("settings.user.no_direct_role")
                    if (alias or "").strip()
                    else t("settings.user.not_checked")
                )
                tip = (
                    t("settings.user.tip_no_role_alias", alias=alias)
                    if (alias or "").strip()
                    else t("settings.user.tip_enter_alias")
                )
            else:
                self._user_role.setObjectName("ValueSM")
                self._user_role.setText(", ".join(str(r) for r in roles))
                tip = t(
                    "settings.user.tip_roles_alias",
                    alias=alias,
                    roles=", ".join(str(r) for r in roles),
                )
            self._user_role.setToolTip(tip)
        except Exception:
            pass

    def _on_token_changed(self, _t: str) -> None:
        """Refresh the identity automatically once a token is entered.

        With a token (and the base URL) set, the identity is re-checked
        without an explicit Test connection (dv-9a40 annotation 2).
        """
        token = self.token_edit.text().strip()
        if token and self.url_edit.text().strip():
            # Let the current event-loop turn finish first, then re-check.
            QTimer.singleShot(0, self._refresh_user_info)
            return
        self._clear_user_info()

    def _clear_user_info(self) -> None:
        """Reset the identity rows (stale identity must not survive edits)."""
        set_last_identity(None)
        try:
            for attr in (
                "_user_identifier",
                "_user_display",
                "_user_super",
                "_user_affil",
                "_user_role",
            ):
                lbl = getattr(self, attr, None)
                if lbl is not None:
                    lbl.setText(t("settings.user.not_checked"))
                    lbl.setObjectName("BodySM")
            if getattr(self, "_user_status", None) is not None:
                self._user_status.setText("")
        except Exception:
            pass

    def _set_user_info(
        self, me: dict[str, Any] | None, status: str = "", checked: bool = False
    ) -> None:
        """Render a /api/users/:me profile into the identity rows.

        checked=False (never queried: no URL/token yet) reads "Not checked
        yet"; checked=True with no payload reads "No user returned"; a
        loaded profile with an absent field reads "Not set" — each state is
        named, never a bare "—" (2026-10-02 P2).
        """
        try:
            me = me if isinstance(me, dict) else {}
            ok = bool(me)
            if not ok:
                empty = (
                    t("settings.user.no_user_returned")
                    if checked
                    else t("settings.user.not_checked")
                )
                self._user_identifier.setText(empty)
                self._user_identifier.setObjectName("BodySM")
                self._user_display.setText(empty)
                self._user_display.setObjectName("BodySM")
                self._user_super.setText(empty)
                self._user_super.setObjectName("BodySM")
                self._user_affil.setText(empty)
                self._user_affil.setObjectName("BodySM")
                self._user_status.setText(status)
                return
            self._user_identifier.setText(str(me.get("identifier") or t("settings.user.not_set")))
            self._user_identifier.setObjectName("ValueSM")
            display = str(
                me.get("displayName")
                or " ".join(
                    p
                    for p in (
                        str(me.get("firstName") or "").strip(),
                        str(me.get("lastName") or "").strip(),
                    )
                    if p
                )
                or t("settings.user.not_set")
            )
            self._user_display.setText(display)
            self._user_display.setObjectName("ValueSM")
            is_super = bool(me.get("superuser"))
            self._user_super.setText(t("settings.user.yes") if is_super else t("settings.user.no"))
            self._user_super.setObjectName("SuccessSM" if is_super else "HintSM")
            self._user_affil.setText(str(me.get("affiliation") or t("settings.user.not_set")))
            self._user_affil.setObjectName("ValueSM")
            self._user_status.setText(status)
        except Exception:
            pass

    def _set_user_rows(self, text: str) -> None:
        """Put every identity row in the same named state (in-flight check)."""
        for attr in (
            "_user_identifier",
            "_user_display",
            "_user_super",
            "_user_affil",
            "_user_role",
        ):
            lbl = getattr(self, attr, None)
            if lbl is not None:
                lbl.setText(text)

    def _refresh_user_info(self) -> None:
        """Fetch identity + alias-collection role off the GUI thread."""
        try:
            base = self.url_edit.text().strip().rstrip("/")
            token = self.token_edit.text().strip()
            alias = self.subtree_edit.text().strip()
        except Exception:
            return
        if not base or not token:
            # Nothing was queried: every row keeps its named unfetched state.
            self._set_user_info(None, t("settings.user.tip_enter_credentials"))
            self._set_collection_role(None, alias, checked=False)
            return
        if self._shell_worker is not None and self._shell_worker.isRunning():
            return  # a test/extension task is running; refreshes on next open
        self._user_status.setText(t("settings.user.checking_identity"))
        self._set_user_rows(t("settings.user.checking"))

        def _fetch() -> tuple[bool, str, str]:
            import json as _json

            try:
                client = DataverseClient(base, token)
                me = client.get_me()
            except Exception:
                me = None
            try:
                roles = client.get_collection_roles(alias) if alias else None
            except Exception:
                roles = None
            return (
                True,
                t("settings.user.identity_title"),
                _json.dumps({"me": me or {}, "roles": roles}),
            )

        worker = _ShellWorker(_fetch, self)
        self._shell_worker = worker
        worker.done.connect(self._on_identity_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_identity_done(self, ok: bool, title: str, message: str) -> None:
        self._shell_worker = None
        try:
            import json as _json

            payload = _json.loads(message or "{}")
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        me = payload.get("me") if isinstance(payload.get("me"), dict) else {}
        roles = payload.get("roles")
        try:
            alias = self.subtree_edit.text().strip()
        except Exception:
            alias = ""
        role_text = ""
        if me:
            self._set_user_info(me, "")
            if isinstance(roles, list) and roles:
                role_text = ", ".join(str(r) for r in roles)
            display = str(
                me.get("displayName")
                or " ".join(
                    p
                    for p in (
                        str(me.get("firstName") or "").strip(),
                        str(me.get("lastName") or "").strip(),
                    )
                    if p
                )
            )
            set_last_identity(
                {
                    "identifier": str(me.get("identifier") or ""),
                    "name": display,
                    "superuser": "yes" if bool(me.get("superuser")) else "no",
                    "affiliation": str(me.get("affiliation") or ""),
                    "role": role_text,
                }
            )
        else:
            self._set_user_info(
                None,
                t("settings.user.verify_failed"),
                checked=True,
            )
            set_last_identity(None)
        self._set_collection_role(list(roles) if isinstance(roles, list) else None, alias)

    def _set_conn_status(self, ok: bool | None, text: str, tip: str = "") -> None:
        """Inline connection verdict next to the Test connection button.

        ok True/False colors the text green/red; None is the neutral
        in-progress tone. No dialog — the result lives where the test ran.
        """
        try:
            token = "SuccessMD" if ok is True else ("DangerMD" if ok is False else "HintSM")
            from ui.icons import icon as _icon
            from ui.theme import TEXT_DANGER, TEXT_SUCCESS

            if ok is True:
                self._conn_icon.setPixmap(
                    _icon("check", color=TEXT_SUCCESS, size=16).pixmap(16, 16)
                )
                self._conn_icon.show()
            elif ok is False:
                self._conn_icon.setPixmap(_icon("x", color=TEXT_DANGER, size=16).pixmap(16, 16))
                self._conn_icon.show()
            else:
                self._conn_icon.hide()
            self._conn_status.setObjectName(token)
            self._conn_status.setText(text)
            self._conn_status.setToolTip(tip or text)
        except Exception:
            pass

    def _probe_connection(
        self, base: str, token: str, outcome: list[tuple[str, str, str]]
    ) -> tuple[bool, str, str]:
        """Run one Test-connection probe off the GUI thread.

        The verdict is the token's, not the host's: /api/info/version
        answers unauthenticated, so it used to report "connected"
        for any key at all. Ask /api/users/:me through the client
        first (dv-oq4q); only an accepted token earns the check.
        """
        title = t("settings.connection.test_title")
        try:
            client = DataverseClient(base, token, timeout=12)
            code, status, detail = client.check_api_token()
        except Exception as exc:
            outcome.append((base, token, "unreachable"))
            return (False, title, t("settings.connection.failed_to_reach", base=base, exc=exc))
        outcome.append((base, token, code))
        if code == "invalid":
            return (False, title, t("settings.connection.invalid_token", status=status))
        if code == "missing":
            return (False, title, t("settings.connection.enter_token"))
        if code == "unreachable":
            return (
                False,
                title,
                t(
                    "settings.connection.failed_to_reach",
                    base=base,
                    exc=detail or t("settings.connection.failed"),
                ),
            )
        if code != "valid":
            return (
                False,
                title,
                t("settings.connection.could_not_verify", base=base, status=status),
            )
        # Token accepted: the public version line is display-only now.
        try:
            r = requests.get(f"{base}/api/info/version", timeout=12)
            r.raise_for_status()
            ver = r.json().get("data", {}).get("version", "?")
        except Exception:
            ver = "?"
        return (True, title, t("settings.connection.connected_to", base=base, version=ver))

    def _test_connection(self) -> None:
        base = self.url_edit.text().strip().rstrip("/")
        if not base:
            self._set_conn_status(False, t("settings.connection.enter_url"))
            return
        token = self.token_edit.text().strip()
        if not token:
            self._set_conn_status(False, t("settings.connection.enter_token"))
            return

        # (base, token, verdict code) filled by the probe thread; the done
        # handler reads it to remember a rejected pair for persist().
        outcome: list[tuple[str, str, str]] = []

        def _probe() -> tuple[bool, str, str]:
            return self._probe_connection(base, token, outcome)

        try:
            self._test_btn.setEnabled(False)
        except Exception:
            pass
        self._set_conn_status(None, t("settings.connection.contacting", base=base))
        if self._shell_worker is not None and self._shell_worker.isRunning():
            self._set_conn_status(None, t("settings.extensions.busy"))
            try:
                self._test_btn.setEnabled(True)
            except Exception:
                pass
            return
        worker = _ShellWorker(_probe, self)
        self._shell_worker = worker
        worker.done.connect(
            lambda ok, title, message: self._on_conn_done(
                ok, title, message, outcome[0] if outcome else None
            )
        )
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _on_conn_done(
        self,
        ok: bool,
        title: str,
        message: str,
        outcome: tuple[str, str, str] | None = None,
    ) -> None:
        self._shell_worker = None
        if outcome is not None:
            pair = (outcome[0], outcome[1])
            if outcome[2] == "invalid":
                self._rejected_token_pair = pair
            elif outcome[2] == "valid" and self._rejected_token_pair == pair:
                self._rejected_token_pair = None
        try:
            self._test_btn.setEnabled(True)
        except Exception:
            pass
        # Inline verdict (no dialog): first line in the label, full text in tooltip.
        first = (message.splitlines()[0] if message else "").strip()
        self._set_conn_status(
            bool(ok),
            first
            or (t("settings.connection.connected") if ok else t("settings.connection.failed")),
            message,
        )
        if ok:
            # A good connection means the token is worth identifying.
            self._refresh_user_info()

    def persist(self, *, warn_invalid: bool = False) -> bool:
        """Validate and write config.json; emit `saved` on success.

        Autosave calls this with ``warn_invalid=False``: a mid-typing
        invalid URL reports inline in the status line instead of
        interrupting with a dialog. Leaving the pane flushes with the
        dialog so a bad URL still blocks navigation (field validation
        is kept; only the Save button is gone, dv-l8wf).
        """
        # Nothing changed: skip the disk/keyring write, the retheme and the
        # dashboard refresh entirely (dv-7cy8).
        if self._snapshot() == self._baseline:
            return True
        # A pair Test connection just saw rejected (401/403) must not be
        # saved as-is; editing the URL or token leaves the pair (dv-oq4q).
        # No network happens here — the verdict is already known.
        current_pair = (
            self.url_edit.text().strip().rstrip("/"),
            self.token_edit.text().strip(),
        )
        if self._rejected_token_pair is not None and current_pair == self._rejected_token_pair:
            self._set_save_status(t("settings.save.token_rejected"))
            if warn_invalid:
                show_warning(
                    self,
                    t("settings.title"),
                    t("settings.save.token_rejected"),
                )
            return False
        old_connection = (
            self._config.dataverse.base_url,
            self._config.dataverse.api_token,
            self._config.dataverse.collection,
            self._config.app.workspace,
        )
        try:
            base = normalise_base_url(self.url_edit.text())
        except ValueError:
            self._set_save_status(t("settings.save.base_url_error"))
            if warn_invalid:
                show_warning(
                    self,
                    t("settings.title"),
                    t("settings.save.base_url_error"),
                )
            return False
        ws = Path(
            self.workspace_edit.text().strip()
            or str(Path.home() / "Documents" / "curation-workspace")
        )
        self._config.dataverse.base_url = base
        self._config.dataverse.api_token = self.token_edit.text().strip()
        collection = self.subtree_edit.text().strip()
        self._config.dataverse.collection = collection
        # ``subtree`` is a property backed by ``collection``; assigning the
        # canonical field already keeps the legacy alias in sync.
        self._config.app.workspace = ws
        self._config.app.tesseract = (self._tool_paths or {}).get("tesseract", "").strip()
        self._config.app.exiftool = (self._tool_paths or {}).get("exiftool", "").strip()
        # Save the theme the switch shows (light/dark).
        self._config.app.theme_mode = self._selected_theme_mode()
        # The credential-store write (and its ACL subprocess) only runs
        # when the (base_url, token) pair actually changed; a theme-only
        # or workspace-only autosave repeats the stored token as-is.
        token_unchanged = (
            base == (self._baseline.get("url") or "").strip().rstrip("/")
            and self._config.dataverse.api_token == (self._baseline.get("token") or "").strip()
        )
        try:
            self._config.save(store_token=not token_unchanged)
            # Apply theme immediately after saving (deduplicated inside:
            # a toggle that already started its fade does not re-apply).
            self._apply_theme()
        except Exception as exc:
            self._set_save_status(t("settings.save.failed", exc=exc))
            # Autosave retries on the next edit/flush: a modal per retry
            # would spam. Status-line only here; the dialog is reserved
            # for the leave path (confirm_leave passes warn_invalid=True).
            if warn_invalid:
                show_critical(
                    self,
                    t("settings.title"),
                    t("settings.save.failed", exc=exc),
                )
            return False
        self._baseline = self._snapshot()
        self._dirty = False
        self._set_save_status(t("settings.save.saved_to"))
        self.saved.emit()
        new_connection = (
            self._config.dataverse.base_url,
            self._config.dataverse.api_token,
            self._config.dataverse.collection,
            self._config.app.workspace,
        )
        if new_connection != old_connection:
            self.configurationChanged.emit()
        return True

    def _selected_theme_mode(self) -> str:
        """Return the mode the segmented control currently shows."""
        for mode, btn in getattr(self, "_theme_buttons", {}).items():
            try:
                if btn.isChecked():
                    return "auto" if mode == "system" else mode
            except Exception:
                continue
        return "light"

    def _apply_theme_buttons(self) -> None:
        """Sync the segmented control with the config's theme mode."""
        raw = str(getattr(self._config.app, "theme_mode", "light") or "light")
        target = "system" if raw == "auto" else raw
        for m, btn in getattr(self, "_theme_buttons", {}).items():
            try:
                btn.blockSignals(True)
                btn.setChecked(m == target)
                btn.blockSignals(False)
            except Exception:
                pass

    def _on_theme_mode_changed(self, mode: str, checked: bool) -> None:
        """Persist the chosen mode at once and paint it live.

        "system" stores "auto"; the resolved palette is applied via
        ``_apply_theme`` (which resolves "auto" against the OS).
        """
        if not checked:
            return
        if self._loading:
            return
        self._config.app.theme_mode = "auto" if mode == "system" else mode
        # Persist first (fast path: theme-only save skips the credential
        # store), which also applies the theme once via persist().
        self._flush_autosave()
        self._apply_theme()

    def _apply_theme(self) -> None:
        """Apply the current theme setting to the app."""
        from PySide6.QtWidgets import QApplication

        from ui.theme import (
            ACTIVE_THEME,
            animate_theme_change,
            apply_theme,
            resolve_theme_mode,
            set_active_theme,
        )

        theme = resolve_theme_mode(self._config.app.theme_mode)
        window = self.window()
        # A fade carrying a switch to the OTHER theme is running (rapid
        # dark->light toggle): its pending swap would repaint the wrong
        # palette at the dimmest point, after this call. Supersede it by
        # bumping the fade generation — its _repaint guard below then
        # no-ops, and its fade-in/restore still cleans the effect up.
        # During fade-in the other fade has no swap left, so a mismatched
        # request falls through to animate_theme_change, which repaints
        # immediately on a window that already carries an effect (dv-8rux).
        pending = getattr(self, "_pending_theme", None)
        if pending is not None and pending != theme:
            self._fade_gen = getattr(self, "_fade_gen", 0) + 1
            self._pending_theme = None
            pending = None
        # The toggle already paints a live switch; do not walk and re-polish
        # every widget again just because Settings was saved (dv-7cy8).
        if theme == ACTIVE_THEME:
            return
        # A fade carrying this very switch is already running (the toggle
        # starts one, then the autosave persist lands inside it): applying
        # again ran a second full retheme synchronously — the multi-second
        # freeze on save-right-after-switching (dv-l8wf). Dedupe only
        # when the running fade targets this theme.
        try:
            effect = window.graphicsEffect()
        except Exception:
            effect = None
        if effect is not None and pending == theme:
            return
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            set_active_theme(theme)
            self._pending_theme = None
            return

        gen = getattr(self, "_fade_gen", 0)

        # Swap the palette at the dimmest point of a short fade, so the
        # change reads as a transition rather than a one-frame cut. The
        # repaint also re-runs every scoped sheet (cards, buttons, tables),
        # which is the half Qt does not do for us (dv-4jm.7).
        def _repaint() -> None:
            if gen != getattr(self, "_fade_gen", 0):
                return  # superseded by a rapid toggle-back (dv-8rux)
            set_active_theme(theme)
            self._pending_theme = None
            apply_theme(app, theme, retheme=True)

        # Fade the window the curator is looking at, not "the first
        # visible top-level" - a process can hold several.
        self._pending_theme = theme
        animate_theme_change(window, _repaint)
