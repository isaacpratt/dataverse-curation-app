"""The File Manifest card: the files, the tree, the filters and the download state."""

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from PySide6.QtCore import QModelIndex, Qt, QTimer
from PySide6.QtGui import QHideEvent, QShowEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
)

from curation.staged_scan import scan_staged_tree
from ui import dialogs
from ui.dataset.helpers import (
    _human_size,
    _manifest_display_for_entry,
)
from ui.dataset.state import DetailState
from ui.i18n import t

if TYPE_CHECKING:
    from ui.preview import PreviewCard

from ui.status_text import status_text
from ui.widgets import (
    SEARCH_DEBOUNCE_MS,
    AppTree,
    WrapRow,
    add_info_tip,
    fit_tree_height,
    make_action_button,
    make_card,
    make_card_footer,
    make_combo,
    make_elided_label,
    make_empty_state,
    make_search_field,
    make_small_body_label,
)


class FilesSection(DetailState):
    """The File Manifest card: the files, the tree, the filters and the download state."""

    def _build_file_manifest_card(self, download_button: QPushButton | None = None) -> QFrame:
        card, _body_unused, _title, header_lay = make_card(t("detail.sections.file_manifest"))
        # The (i) explains the File checks card: what it covers, how the
        # folder > file > check tree reads, and where dataset-level results
        # live (dv-z52k, restoring what fffb023 wrongly deleted as dead
        # chrome — the Download Dataset tool explains that action, not the
        # card's contents).
        add_info_tip(
            header_lay,
            t("detail.files.tip"),
            name=t("detail.sections.file_manifest"),
        )
        _body_unused.setContentsMargins(0, 0, 0, 0)
        _body_unused.setSpacing(0)
        # The title bar carries the title + (i) and every tool (2026-11-24):
        # search, status filter, Verify files, Open folder, Collapse all
        # live on the card header row.
        self._open_folder_btn = make_action_button(
            t("detail.files.open_folder"), kind="cell", size="sm"
        )
        self._open_folder_btn.setToolTip(t("detail.files.open_folder_tip"))
        self._open_folder_btn.clicked.connect(self._on_open_folder)
        # Expand/Collapse all toggle for the folder > file > check tree.
        self._expand_btn = make_action_button(
            t("detail.files.collapse_all"), kind="cell", size="sm"
        )
        self._expand_btn.setToolTip(t("detail.files.expand_tip"))
        self._expand_btn.clicked.connect(self._on_toggle_expand_all)
        # The rail jumps to this label, which lives on the card's own
        # header line: one header per card, no duplicate heading above it
        # (dv-gfx.5 / dv-gfx.7).
        self._file_checks_heading = _title
        lay = QVBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # The title bar carries the title + (i); every tool rides on the same
        # row (dv-bgqt): the search field is the stretchy item and the action
        # buttons are the compact cell face, so the header stays one line at
        # the 960px floor instead of stacking a filter row above a button row.
        tools_lay = QHBoxLayout()
        tools_lay.setContentsMargins(0, 0, 0, 0)
        tools_lay.setSpacing(5)
        self._file_filter = make_search_field(
            t("detail.files.filter_placeholder"), height=32, min_width=40
        )
        self._file_filter.setAccessibleName(t("detail.files.filter_placeholder"))
        # User edits only: a programmatic set (a restore, a clear on
        # rebuild) must not rebuild the deferred tree (dv-zazk).
        self._file_filter.textEdited.connect(self._on_file_filter)
        # The field's own clear affordance is a user edit that arrives as
        # textChanged, not textEdited - clearing is always intentional.
        self._file_filter.textChanged.connect(self._on_file_filter_cleared)
        tools_lay.addWidget(self._file_filter, 1)
        self._scan_filter = make_combo(
            [
                (label, key)
                for label, key in [
                    (t("detail.files.filter_all"), "all"),
                    (t("detail.files.filter_issues"), "issues"),
                    (t("detail.files.filter_errors"), "errors"),
                    (t("detail.files.filter_warnings"), "warnings"),
                    (t("detail.files.filter_skipped"), "skipped"),
                    (t("detail.files.filter_clean"), "clean"),
                    (t("detail.files.filter_no_check"), "unchecked"),
                ]
            ],
            height=32,
            min_width=90,
        )
        self._scan_filter.currentIndexChanged.connect(lambda _i: self._apply_file_filter_internal())
        # A combo sized to its longest option ("No check") would reserve more
        # width than the header has at 960 (dv-bgqt): the floor comes from a
        # content length, not from the items (the metadata filter's pattern).
        self._scan_filter.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self._scan_filter.setMinimumContentsLength(6)
        self._scan_filter.setMaximumWidth(120)
        tools_lay.addWidget(self._scan_filter)
        # The action buttons keep their labels but take the compact cell face
        # (0 8px padding, small text) so the remaining buttons fit beside
        # the filters.
        self._tools_wrap = WrapRow()
        tools_lay.addWidget(self._tools_wrap)
        # Verify files button (created by the page, passed in)
        if download_button is not None:
            self._tools_wrap.add(download_button)
        # Open folder / Collapse all
        self._tools_wrap.add(self._open_folder_btn)
        self._tools_wrap.add(self._expand_btn)
        # The tools row IS the card header's trailing content: reparent the
        # widgets into the header layout (a layout can only have one parent).
        header_lay.addLayout(tools_lay)
        # NOTE: tree + footer live in a flush sub-layout so the header keeps
        # its top radius and the footer keeps its bottom radius.
        cast(QVBoxLayout, card.layout()).addLayout(lay)

        # Tree: folder > file > check hierarchy (Carbon-inspired, native QTreeView).
        # Column 0 carries the tree (caret + indent + icons); Size/Format/Scan
        # mirror the old table columns. Check nodes show the full untruncated
        # message; details live in the tooltip.
        # AppTree: the standard header chrome (square top-left flush with the
        # card's top bar, transparent scrollbar lanes so the vertical
        # scrollbar starts below the header row, themed header sections).
        self._file_tree = AppTree(row_height=30, flush=True)
        self._file_tree.clicked.connect(self._on_tree_clicked)
        self._file_tree.expanded.connect(self._on_tree_expansion_changed)
        self._file_tree.collapsed.connect(self._on_tree_expansion_changed)
        # Right-click a check node to set its disposition (dv-32x).
        self._file_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._file_tree.customContextMenuRequested.connect(self._on_file_context_menu)
        # No internal scrollbars: the manifest card grows to fit every
        # visible row and the page canvas scrolls instead.
        self._file_tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._file_tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self._file_tree, 1)
        # The zero-file state: the shared empty/error block (dv-wmcp). It
        # replaces the tree rather than sitting under it, so an empty
        # manifest reads like every other empty section.
        self._file_empty = make_empty_state(
            "folder-open",
            t("detail.files.no_files"),
            t("detail.files.no_files_hint"),
            t("detail.header.load_metadata"),
            self._on_load_metadata,
        )
        self._file_empty.setVisible(False)
        lay.addWidget(self._file_empty, 1)
        # Compat alias: old code paths referenced _file_table; keep a None
        # placeholder so stray attribute access fails loudly, not silently.
        self._file_table = None
        # The manifest tree is built lazily (dv-dmmc): rows are populated
        # first (counts, filters), and the tree model is built on first
        # use of the file checks section.
        self._file_tree_rows: list[Any] = []
        self._file_tree_built: bool = False
        # Debounce the manifest filter (dv-zazk): the deferred tree rebuild
        # is the expensive half, so five keystrokes must build it once, not
        # five times. One single-shot timer of its own, on the same 200 ms
        # the log search uses - no generic debounce layer.
        self._file_filter_timer = QTimer(self)
        self._file_filter_timer.setSingleShot(True)
        self._file_filter_timer.setInterval(SEARCH_DEBOUNCE_MS)
        self._file_filter_timer.timeout.connect(self._apply_file_filter_internal)
        # The text the tree was last built for: a hide/show round trip
        # catches up an edit that was still debouncing.
        self._file_filter_applied: str = ""

        # Footer: showing X of Y + total size
        footer, fl = make_card_footer()
        # Both footer labels elide: "No files yet - load metadata to see
        # the Dataverse file list." is a long sentence, and a label that
        # cannot wrap would set the card's minimum width for the whole
        # card (the page then scrolls sideways).
        self._file_footer_left = make_elided_label(t("detail.files.no_files"), object_name="BodySM")
        fl.addWidget(self._file_footer_left, 1)
        fl.addStretch()
        # The file section's own summary: checks across report.files[], not
        # the dataset-level totals in the Automated checks card (dv-yg6).
        self._file_checks_summary = make_small_body_label("", wrap=False)
        fl.addWidget(self._file_checks_summary, 0)
        self._file_footer_right = make_small_body_label("", wrap=False)
        fl.addWidget(self._file_footer_right, 0)
        lay.addWidget(footer)

        # Hidden checks list for compatibility (was QListWidget; now we show inline)
        # Keep _file_checks as simple list for optional advanced view
        self._file_checks_data: dict[str, list[Any]] = {}
        return card

    def _update_file_checks_summary(self) -> None:
        """Return a file-checks summary built from per-file results only."""
        try:
            from engine.status import summarize

            report = getattr(self, "_report", None)
            checks = [c for f in report.files for c in f.checks] if report is not None else []
            if not checks:
                self._file_checks_summary.setText("")
                return
            summary = summarize(checks)
            total_checks = (
                summary["passed"]
                + summary["failed-warning"]
                + summary["failed-error"]
                + summary["skipped"]
            )
            file_base = t(
                "detail.auto_checks.summary_counts",
                passed=summary["passed"],
                total=total_checks,
            )
            file_detail = t(
                "detail.auto_checks.summary_breakdown",
                warnings=summary["failed-warning"],
                errors=summary["failed-error"],
                skipped=summary["skipped"],
            )
            self._file_checks_summary.setText(file_base)
            self._file_checks_summary.setToolTip(file_base + " · " + file_detail)
        except Exception:
            self._file_checks_summary.setText("")

    def _refresh_files_placeholder(self) -> None:
        # Note: Run checks / Export stay enabled at all times — without
        # staged files or a report they explain themselves via dialogs.
        # Prefer the inventory view whenever we have one: canonical
        # Dataverse paths plus a per-file staged checkmark. The raw staged
        # listing is only a fallback when no inventory was ever loaded
        # (its basenames can differ from directoryLabel paths).
        staged = self._dl_mgr.files_dir(self._pid)
        # The one walk of the staged tree for this refresh (dv-t5b7 part
        # B): the manifest, the Dataset-checks card and the content rules
        # all read this scan instead of walking the directory themselves.
        scan = scan_staged_tree(staged, refresh=True)
        if self._inventory:
            self._populate_from_inventory()
            try:
                n_staged = sum(
                    1 for _r in getattr(self, "_all_file_rows", []) if self._is_staged(_r[0])
                )
                if staged.exists():
                    self._set_status(
                        t(
                            "detail.status.inventory_summary",
                            count=len(self._all_file_rows),
                            staged=n_staged,
                            path=staged,
                        )
                    )
            except Exception:
                pass
        elif staged.exists():
            files = list(scan.files)
            self._populate_file_table_staged(files)
            self._set_status(t("detail.status.staged", count=len(files), path=staged))
        else:
            self._set_file_tree_empty()
            self._file_footer_left.setText(t("detail.files.no_files_hint"))
            self._file_checks_summary.setText("")
            self._file_footer_right.setText("")
        self._show_file_empty(not getattr(self, "_all_file_rows", None))
        # This refresh is a use of the file checks section: when rows
        # exist but the deferred tree has not been built yet, build it
        # now. The zero-file placeholder above is left as is.
        if not getattr(self, "_file_tree_built", False) and getattr(self, "_all_file_rows", None):
            self._ensure_file_tree_built()
        self._refresh_curation_preview()
        self._refresh_workflow()

    def _show_file_empty(self, empty: bool) -> None:
        """Swap the manifest tree for the shared empty block (dv-wmcp).

        Never raises: a section that cannot swap still shows something.
        """
        card = getattr(self, "_file_empty", None)
        if card is None:
            return
        try:
            card.setVisible(bool(empty))
            self._file_tree.setVisible(not empty)
        except Exception:
            pass

    def _populate_file_table_staged(self, files: list[Path]) -> None:
        import mimetypes

        self._all_file_rows = []
        for path in files:
            try:
                rel = (
                    path.relative_to(self._dl_mgr.files_dir(self._pid)).as_posix()
                    if path.is_relative_to(self._dl_mgr.files_dir(self._pid))
                    else path.name
                )
            except (ValueError, OSError):
                rel = path.name
            mime = mimetypes.guess_type(path.name)[0] or ""
            try:
                size = path.stat().st_size
            except OSError:
                continue
            ext = (
                Path(rel).suffix.lower().lstrip(".").upper()
                or mime.split("/")[-1].upper()
                or "FILE"
            )
            self._all_file_rows.append((rel, size, ext, rel))
        self._staged_files = files
        self._apply_file_filter_internal()
        # Staged fallback: every listed file is on disk by construction, so
        # the File checks action reads "Verify Files" (dv-gs5).
        try:
            self._dl_btn.setText(t("detail.header.verify_files"))
            self._dl_btn.setToolTip(t("detail.header.verify_files_tip"))
        except Exception:
            pass

    def _populate_from_inventory(self) -> None:
        # Repopulate from the current inventory: a later refresh (for
        # example the file checks section refresh after the open path
        # already populated the rows) must not duplicate them.
        self._all_file_rows = []
        for e in self._inventory if isinstance(self._inventory, list) else []:
            if not isinstance(e, dict):
                continue
            inv_path = str(e.get("path", "") or "")
            if not inv_path:
                continue
            display, size, fmt = _manifest_display_for_entry(e)
            # Row 4th element keeps the inventory (.tab) path so tooltips can
            # name the server derivative behind a displayed original.
            self._all_file_rows.append((display, size, fmt, inv_path))
        # Cheap filter pass only (rows + counts + header state): the tree
        # model build is deferred until the file checks section is used
        # (first access), so opening the page stays fast.
        rows = self._apply_file_filter_rows()
        # A metadata refresh can swap the inventory after the tree was
        # built: rebuild it from the current rows instead of leaving the
        # previous file list on screen (dv-7b79).
        if getattr(self, "_file_tree_built", False):
            self._rebuild_file_tree(rows)
            self._update_expand_btn()

    def _set_file_row(
        self, row: int, path: str, size: int, fmt: str, scan: str, downloaded: bool = False
    ) -> None:
        # Legacy table API removed with the tree view; kept as a no-op guard
        # so any external callers fail gracefully during migration.
        return None

    def _is_staged(self, path: str) -> bool:
        """Check whether the inventory path is staged locally.

        Checks the exact directoryLabel path first, then falls back to a
        basename match anywhere under files_dir: server bundles have not
        always preserved subfolders, and without the fallback every file
        reads as "not downloaded" (and Download All re-prompts forever).
        Uses a cached name set (no per-row tree walk, glob-safe).
        """
        try:
            root = self._dl_mgr.files_dir(self._pid)
            if not path:
                return False
            try:
                direct = self._dl_mgr._contained(root, path)
            except Exception:
                direct = None
            try:
                if direct is not None and direct.is_file():
                    return True
            except OSError:
                pass
            base = Path(path).name
            if not base:
                return False
            # Cached staged-name set built by _refresh_download_state /
            # _populate_* (avoids O(files × walk) rglob(base) which also
            # misbehaves on names with *?[] glob chars).
            cached = getattr(self, "_staged_names_cache", None)
            if isinstance(cached, set):
                return base in cached
            # No cached set yet: the shared scan (dv-t5b7 part B) walks
            # once and is remembered for the rest of the refresh.
            return base in scan_staged_tree(root).names
        except Exception:
            return False

    def _refresh_download_state(self) -> None:
        """Reflect staged state on the File checks action button (dv-gs5).

        Nothing (or only part of the inventory) staged → "Download Dataset";
        every file staged → "Verify Files". The count stays in the tooltip
        so the button label never changes width with the inventory size.
        """
        # Rail inputs: counts are captured here (the single place that
        # already walks the staged folder) so _refresh_workflow never stats.
        self._staged_n = 0
        self._staged_total = 0
        try:
            btn = getattr(self, "_dl_btn", None)
            if btn is None:
                self._refresh_workflow()
                return
            rows = getattr(self, "_all_file_rows", []) or []
            if not rows:
                btn.setText(t("detail.header.download_all"))
                btn.setToolTip(t("detail.header.download_dataset_tip"))
                self._refresh_workflow()
                return
            root = self._dl_mgr.files_dir(self._pid)
            # The shared scan (dv-t5b7 part B): the refresh walked the
            # staged tree once, so the paths and names are already here.
            scan = scan_staged_tree(root)
            staged_paths: set[str] = set(scan.rel_paths)
            staged_names: set[str] = set(scan.names)
            # Cache for _is_staged fast path (avoids per-row walks).
            try:
                self._staged_names_cache = set(staged_names)
                self._staged_paths_cache = set(staged_paths)
            except Exception:
                pass
            n_staged = sum(
                1
                for (path, _s, _f, _o) in rows
                if (path in staged_paths) or (Path(path).name in staged_names)
            )
            total = len(rows)
            self._staged_n = n_staged
            self._staged_total = total
            # Header grammar: text-only major action in every state; the
            # count in the label ("Downloaded (N)") is the status cue.
            if total and n_staged >= total:
                btn.setText(t("detail.header.verify_files"))
                btn.setToolTip(t("detail.header.verify_files_tip"))
            else:
                btn.setText(t("detail.header.download_all"))
                btn.setToolTip(
                    t(
                        "detail.files.staged_tip",
                        staged=n_staged,
                        total=total,
                    )
                    if n_staged
                    else t("detail.header.download_dataset_tip")
                )
        except Exception:
            pass
        self._refresh_workflow()

    def _on_open_folder(self) -> None:
        """Open the staged download folder in the desktop file explorer."""
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        staged = self._dl_mgr.files_dir(self._pid)
        target = staged if staged.exists() else self._dl_mgr.dataset_dir(self._pid)
        if not target.exists():
            dialogs.show_info(
                self,
                t("detail.files.open_folder"),
                t("detail.files.open_folder_nothing"),
            )
            return
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.resolve())))
        except Exception as exc:
            dialogs.show_warning(
                self,
                t("detail.files.open_folder"),
                t("detail.files.could_not_open", path=target, exc=exc),
            )

    def _on_file_filter(self, _text: str) -> None:
        """Arm the debounced rebuild after a user edit (dv-zazk)."""
        self._file_filter_timer.start()

    def _on_file_filter_cleared(self, text: str) -> None:
        """Treat the clear affordance as the user edit it is (dv-zazk)."""
        if not text:
            self._on_file_filter(text)

    def hideEvent(self, event: QHideEvent) -> None:
        """Drop a pending rebuild when the page goes away (dv-zazk).

        A debounce that outlives the page would rebuild a tree nobody is
        looking at; the show half of the contract catches the edit up.
        """
        super().hideEvent(event)
        try:
            self._file_filter_timer.stop()
        except Exception:
            pass

    def showEvent(self, event: QShowEvent) -> None:
        """Catch up an edit that was still debouncing while hidden."""
        super().showEvent(event)
        try:
            if getattr(self, "_file_tree_built", False) and (
                self._file_filter.text() or ""
            ) != getattr(self, "_file_filter_applied", ""):
                self._apply_file_filter_internal()
        except Exception:
            pass

    def _apply_file_filter_internal(self) -> None:
        rows = self._apply_file_filter_rows()
        self._file_filter_applied = self._file_filter.text() or ""
        self._rebuild_file_tree(rows)
        self._update_expand_btn()

    def _row_matches_search(self, row: Any, filt: str, by_path: dict[str, Any]) -> bool:
        """Whether one row survives the search-text filter."""
        if not filt:
            return True
        path = row[0]
        if filt not in path.lower():
            # Keep a file if one of its check messages matches.
            entry = by_path.get(path)
            hay = " ".join(
                (c.check_id + " " + c.message).lower() for c in (entry.checks if entry else [])
            )
            if filt not in hay:
                return False
        return True

    def _filter_file_rows(self) -> tuple[list[Any], list[Any]]:
        """Filter the file rows by the search text and the status filter.

        Returns (rows, all_rows): the rows that survive the filter and
        the full row list (for the counts).
        """
        from engine.status import classify
        from ui.checks_tree import matches_status_filter

        filt = (self._file_filter.text() or "").lower().strip()
        try:
            status_filt = self._scan_filter.currentData() or "all"
        except Exception:
            status_filt = "all"
        all_rows = list(getattr(self, "_all_file_rows", []))
        by_path = {}
        if self._report is not None:
            by_path = {f.path: f for f in self._report.files}

        def _row_badges(path: str) -> list[str]:
            entry = by_path.get(path)
            if not entry or not entry.checks:
                return []
            return [classify(c) for c in entry.checks]

        def _scan_text(path: str) -> str:
            entry = by_path.get(path)
            if self._report is None:
                return ""
            if entry is None:
                return t("detail.files.not_in_report")
            if not entry.checks:
                return t("detail.files.no_automated_check")

            return status_text(entry.checks)

        rows = []
        for r in all_rows:
            if not self._row_matches_search(r, filt, by_path):
                continue
            if not matches_status_filter(_scan_text(r[0]), _row_badges(r[0]), status_filt):
                continue
            rows.append(r)
        return rows, all_rows

    def _set_file_footer_counts(self, rows: list[Any], all_rows: list[Any]) -> None:
        """Refresh the footer counts from the rows and the total."""
        total = sum(r[1] for r in all_rows)
        self._file_footer_left.setText(
            t(
                "detail.files.showing",
                shown=len(rows),
                total=len(all_rows),
            )
        )
        self._file_footer_right.setText(
            t("detail.files.total_size", size=_human_size(total)) if total else ""
        )

    def _apply_file_filter_rows(self) -> list[Any]:
        """Cheap pass: filter rows, refresh counts, and keep header state in step.

        Only the tree model build (build_tree_model plus the expand, column
        fit, caret sync and height passes) is deferred until the file checks
        section is used (first access). The summary and staged/download
        button were part of the old full rebuild on the open path; they stay
        here so opening a dataset shows their current state (dv-7b79).
        """
        rows, all_rows = self._filter_file_rows()
        self._file_tree_rows = rows
        self._set_file_footer_counts(rows, all_rows)
        self._update_file_checks_summary()
        self._refresh_download_state()
        return rows

    def _rebuild_file_tree(self, rows: list[Any]) -> None:
        """Build the tree model from the filtered rows and fit it."""
        from ui.checks_tree import build_tree_model

        model = build_tree_model(
            rows,
            self._report,
            self._is_staged,
            _human_size,
            inventory=self._inventory if isinstance(self._inventory, list) else None,
            dispositions=self._dispositions_map(),
        )
        # The header's signals are blocked while the tree is rebuilt and
        # the columns are fitted to their content: sectionResized persists
        # the layout, so an auto-fit would overwrite the widths the user
        # saved before the restore below can apply them.
        layout = self._layout_for("dataset_files", self._file_tree.header())
        with layout.suppressed():
            try:
                self._file_tree.setModel(model)
                self._file_tree.expandToDepth(0)
                # Auto-expand files with issues so findings are visible.
                issue_prefixes = (t("status.error"), t("status.warning"))
                for r in range(model.rowCount()):
                    folder = model.item(r, 0)
                    if folder is not None and folder.hasChildren():
                        for i in range(folder.rowCount()):
                            scan = folder.child(i, 3).text() if folder.child(i, 3) else ""
                            if scan.startswith(issue_prefixes):
                                idx = model.index(i, 0, model.index(r, 0))
                                self._file_tree.expand(idx)
                    else:
                        scan = model.item(r, 3).text() if model.item(r, 3) else ""
                        if scan.startswith(issue_prefixes):
                            self._file_tree.expand(model.index(r, 0))
                # Size every column to its content (Name keeps a 260px
                # floor; Size/Format/Scan need real width too, or long
                # formats like application/x-spss-sav get truncated).
                self._file_tree.fit_columns_to_contents(floors={0: 260})
                self._sync_tree_carets()
            except Exception:
                pass
        # The tree now exists: remember that the view has been used.
        self._file_tree_built = True
        # Re-apply the saved layout (the user's widths win over the fit).
        self._track_table_widths("dataset_files", self._file_tree.header())
        self._fit_file_tree_height()

    def _ensure_file_tree_built(self) -> None:
        """Build the manifest tree model if it has not been built yet.

        The tree is built on first use of the file checks section; until
        then the rows exist but the tree model does not.
        """
        if not getattr(self, "_file_tree_built", False):
            # The rows are already filtered (and the header state already
            # refreshed) on the open path: only the tree build is deferred.
            self._rebuild_file_tree(list(getattr(self, "_file_tree_rows", [])))
            self._update_expand_btn()

    def _on_tree_expansion_changed(self, _index: QModelIndex | None = None) -> None:
        self._sync_tree_carets()
        self._update_expand_btn()
        self._fit_file_tree_height()

    def _fit_file_tree_height(self) -> None:
        """Grow the manifest tree to its visible rows (no inner scroll).

        The tree lives on the page's scroll canvas, so an inner scrollbar
        only traps the wheel. Delegates to the kit's content-fit helper
        (the same one the review-config checks tree uses).
        """
        fit_tree_height(self._file_tree, row_height=30, floor=80)

    def _sync_tree_carets(self) -> None:
        """Re-sync folder icons with the manifest tree's expanded state."""
        try:
            from ui.checks_tree import update_carets

            model = self._file_tree.model()
            if model is not None:
                update_carets(model, self._file_tree.isExpanded)
        except Exception:
            pass

    def _tree_has_collapsed(self) -> bool:
        """Check whether any expandable manifest node is currently collapsed."""
        try:
            model = self._file_tree.model()
            if model is None or model.rowCount() == 0:
                return False
            stack = [self._file_tree.rootIndex()]
            while stack:
                parent = stack.pop()
                for r in range(model.rowCount(parent)):
                    idx = model.index(r, 0, parent)
                    if model.hasChildren(idx):
                        if not self._file_tree.isExpanded(idx):
                            return True
                        stack.append(idx)
            return False
        except Exception:
            return False

    def _update_expand_btn(self) -> None:
        """Keep the toggle label in sync with the tree's real state."""
        try:
            self._expand_btn.setText(
                t("detail.files.collapse_all")
                if not self._tree_has_collapsed()
                else t("detail.files.expand_all")
            )
        except Exception:
            pass

    def _on_toggle_expand_all(self) -> None:
        """Expand every node when any is collapsed; otherwise collapse all."""
        try:
            # Using the expand/collapse control is a use of the file
            # checks view: build the deferred tree first, if needed.
            self._ensure_file_tree_built()
            if self._tree_has_collapsed():
                self._file_tree.expandAll()
            else:
                self._file_tree.collapseAll()
            self._sync_tree_carets()
            self._update_expand_btn()
            self._fit_file_tree_height()
        except Exception:
            pass

    def _on_file_selected(self, row: int, _col: int) -> None:
        # Legacy table slot (pre-tree). Kept so old signal wiring fails
        # loudly in one place instead of scattered AttributeErrors.
        return None

    def _build_preview_card(self) -> "PreviewCard":
        """Sidebar file preview (dv-koz): the head of the clicked manifest file."""
        from ui.preview import PreviewCard

        return PreviewCard(on_open_folder=self._on_open_folder, parent=self)

    def _show_preview_for_file(self, path: str) -> None:
        """Route a manifest click into the preview card (dv-koz)."""
        try:
            staged = self._dl_mgr.files_dir(self._pid)
        except Exception:
            staged = None
        if self._preview_card is None:
            return
        candidate = (Path(staged) / path) if staged else Path(path)
        try:
            if candidate.is_file():
                kind = self._preview_card.set_path(candidate, rel=path)
            else:
                kind = self._preview_card.set_not_staged(rel=path)
        except Exception:
            kind = "error"
        try:
            self._log_action(
                "preview_rendered",
                path,
                {"path": str(path), "kind": str(kind)},
            )
        except Exception:
            pass
