"""The page header: the title link, the status pill, and the curation preview."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QWidget,
)

from curation.staged_scan import scan_staged_tree
from curation.storage import finding_key
from engine.checks.sensitivity_check import result_message
from ui.check_titles import (
    check_summary,
    check_title,
)
from ui.dataset.helpers import _pill_state
from ui.dataset.state import DetailState
from ui.i18n import t
from ui.theme import (
    BORDER_SUBTLE,
    STATE_ERROR_BG,
    STATE_ERROR_BORDER,
    STATE_SUCCESS_GRAPHIC,
    STATE_WARNING_BORDER,
    STATE_WARNING_GRAPHIC,
    STATE_WARNING_INK,
    STATE_WARNING_SURFACE,
    SURFACE_SUBTLE,
    SURFACE_TINT,
    TEXT_AMBER,
    TEXT_DANGER,
    TEXT_MUTED,
    TEXT_SUCCESS,
    selectable_labels,
)
from ui.widgets import (
    make_action_button,
    make_small_body_label,
    set_badge_label,
    set_sheet,
)


class HeaderSection(DetailState):
    """The page header: the title link, the status pill, the ring and the curation preview."""

    def _update_header_link(self, metadata: dict[str, Any] | None = None) -> None:  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
        # Defensive: runs mid-__init__ before all header widgets exist, and
        # again on every metadata load (cached metadata makes `meta` truthy
        # on the very first call — see the reopen crash this guards).
        meta = metadata if metadata is not None else self._metadata
        version_state = ""
        if isinstance(meta, dict):
            latest = meta.get("latestVersion") or {}
            version_state = (latest.get("versionState") or "").upper()
        # Badge (words match the dashboard status column; color is per
        # label via the kit's badge face, DOI-badge chrome). A failed lock
        # probe is unknown, not a confident Draft / not-in-review answer.
        in_review = getattr(self, "_in_review", False)
        review_refusal = getattr(self, "_in_review_refusal", {})
        review_unknown = in_review is None and bool(review_refusal)
        status_pill = getattr(self, "_status_pill", None)
        if status_pill is not None:
            if review_unknown:
                pill_text = t("detail.header.review_state_unknown")
                self._dress_pill(
                    status_pill,
                    pill_text,
                    pill_text,
                    background=STATE_WARNING_SURFACE,
                    foreground=STATE_WARNING_INK,
                    border=STATE_WARNING_BORDER,
                )
                reason = str(review_refusal.get("reason") or t("common.unknown"))
                detail = str(review_refusal.get("detail") or "")
                status_pill.setToolTip(
                    t(
                        "detail.header.review_state_unknown_tooltip",
                        reason=reason,
                        detail=detail,
                    ).strip()
                )
            else:
                _pill_name, pill_text = _pill_state(version_state, in_review is True)
                self._dress_pill(status_pill, pill_text, pill_text)
                status_pill.setToolTip("")
        # Contact/date
        if meta and isinstance(meta, dict):
            latest = meta.get("latestVersion") or {}
            blocks = latest.get("metadataBlocks") or {}
            cite = blocks.get("citation", {}) if isinstance(blocks, dict) else {}
            fields = cite.get("fields", []) if isinstance(cite, dict) else []
            depositor = ""
            for f in fields:
                if f.get("typeName") == "datasetContact":
                    v = f.get("value", [])
                    if isinstance(v, list) and v:
                        first = v[0]
                        name = (
                            first.get("datasetContactName", {}).get("value", "")
                            if isinstance(first.get("datasetContactName"), dict)
                            else ""
                        )
                        depositor = name or t("common.em_dash")
                    break
            # Prefer the real Dataverse title when metadata arrives (TopNav chips use it)
            try:
                from curation.client import extract_title

                real_title = extract_title(latest) if isinstance(latest, dict) else ""
                if real_title and real_title != self._title:
                    self._title = real_title
                    try:
                        self.titleChanged.emit(self._pid, self._title)
                    except Exception:
                        pass
            except Exception:
                pass
            depositor_lbl = getattr(self, "_depositor_lbl", None)
            if depositor_lbl is None:
                return
            depositor_lbl.setText(
                t("detail.header.submitted_by", depositor=depositor)
                if depositor
                else f"{self._pid}"
            )
            # Say which date it is: the version state picks the phrase, so
            # the line never shows a bare date (dv-gfx.2).
            created = str(latest.get("createTime") or "")[:10]
            published = str(latest.get("publicationDate") or "")[:10]
            updated = str(latest.get("lastUpdateTime") or "")[:10]
            if version_state == "DRAFT" or published:
                if version_state == "DRAFT" and created:
                    date_text = t("detail.header.date_created", date=created)
                elif published:
                    date_text = t("detail.header.date_published", date=published)
                else:
                    date_text = ""
            else:
                date_text = (
                    t("detail.header.date_updated", date=updated)
                    if updated
                    else t("detail.header.date_created", date=created)
                    if created
                    else ""
                )
            if date_text:
                depositor_lbl.setText(depositor_lbl.text() + date_text)
        url = f"{self._config.dataverse.base_url}/dataset.xhtml?persistentId={self._pid}" + (
            "&version=DRAFT" if version_state == "DRAFT" else ""
        )
        id_badge = getattr(self, "_id_badge", None)
        if id_badge is not None:
            # The DOI chip is a button, not rich text: its click opens the
            # dataset in the system browser (dv-gfx.2).
            id_badge.setText(self._pid)
            id_badge.setToolTip(
                (
                    t("detail.header.open_link_draft")
                    if version_state == "DRAFT"
                    else t("detail.header.open_link")
                )
                + f"\n{url}"
            )
            try:
                from PySide6.QtCore import QUrl

                _u = QUrl(url)
                self._doi_url_value = url
                if getattr(self, "_doi_url", None) != url:
                    # Rewire the handler only when the target actually
                    # changed. Qt warns when a bare disconnect() finds
                    # nothing connected, so drop the old slot through its
                    # stored handle instead.
                    self._doi_url = url
                    try:
                        old = getattr(self, "_doi_open", None)
                        if old is not None:
                            id_badge.clicked.disconnect(old)
                    except (RuntimeError, TypeError):
                        pass
                    self._doi_open = self._open_doi_url
                    id_badge.clicked.connect(self._open_doi_url)
            except Exception:
                pass
        title_lbl = getattr(self, "_title_lbl", None)
        if title_lbl is not None:
            title_lbl.setText(self._title)

    def _open_doi_url(self, _checked: bool = False) -> None:
        """Open the DOI chip's target in the system browser (dv-gfx.2)."""
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices

            QDesktopServices.openUrl(QUrl(getattr(self, "_doi_url_value", "")))
        except Exception:
            pass

    def _refresh_metadata_button(self) -> None:
        """Load vs Reload Metadata — cached metadata means a re-fetch is possible."""
        btn = getattr(self, "_load_meta_btn", None)
        if btn is None:
            return
        if self._metadata is not None or getattr(self, "_changes_loaded", False):
            btn.setText(t("detail.header.reload_metadata"))
            btn.setToolTip(t("detail.header.reload_metadata_tip"))
        else:
            btn.setText(t("detail.header.load_metadata"))
            btn.setToolTip(t("detail.header.load_metadata_tip"))

    def _check_button_text(self) -> str:
        """Primary action label — driven by how far the check run has got (dv-gs5).

        fresh: stage the dataset and run everything; dataset-only: the file
        pass is still missing; both: the whole run can be repeated.
        """
        report = getattr(self, "_report", None)
        if report is None:
            return t("detail.header.run_automatic_checks")
        dataset_results = list(getattr(report, "dataset_checks", []) or [])
        file_results = [c for f in (getattr(report, "files", []) or []) for c in (f.checks or [])]
        if dataset_results and not file_results:
            return t("detail.header.run_file_checks")
        return t("detail.header.rerun_automatic_checks")

    def _refresh_check_button(self) -> None:
        """Keep the primary button's label in step with the current report."""
        btn = getattr(self, "_check_btn", None)
        if btn is not None:
            btn.setText(self._check_button_text())

    def _refresh_header_actions(self) -> None:
        """Repaint both section-header buttons and the primary label (dv-gs5)."""
        self._refresh_metadata_button()
        self._refresh_check_button()

    def _update_curation_pill(self) -> None:
        """Show the Dataverse curation label (if any) next to the status pill."""
        label = ""
        tip = t("detail.header.curation_label_tooltip")
        try:
            label = str((self._curation or {}).get("label") or "").strip()
            when = str((self._curation or {}).get("time") or "")[:16].replace("T", " ")
            who = str((self._curation or {}).get("assigner") or "").strip()
            if label and (when or who):
                tip = t(
                    "detail.header.curation_label_set_by",
                    label=label,
                    when=when,
                    who=who,
                ).strip()
        except Exception:
            label = ""
        try:
            if label:
                self._dress_pill(self._curation_pill, label, label)
                self._curation_pill.setToolTip(tip)
                self._curation_pill.setVisible(True)
            else:
                self._curation_pill.setVisible(False)
        except Exception:
            pass

    def _refresh_curation_preview(self) -> None:  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
        """Populate Dataset-checks card: dataset-level results + summary.

        Per-file results live in the File Manifest tree (folder > file >
        check) to avoid duplicating 80+ rows here. This card shows dataset
        checks (inventory.*) with full messages, plus aggregate counts.

        The summary counts are computed and painted synchronously — they are
        the first thing a curator reads. The row *bodies* (icons, labels,
        disposition combos, evidence drawers) are built after the first paint
        on a widget-owned timer so a slow machine gets its first frame
        without waiting for every row (dv-vhvm, dv-qwr8). A generation token
        drops a pending build when a newer refresh supersedes it.
        """
        try:
            from engine.runner import list_planned_checks
            from engine.status import summarize

            staged = self._dl_mgr.files_dir(self._pid)
            if staged.exists():
                # The shared scan (dv-t5b7 part B): the refresh already
                # walked the staged tree once, so this is a cache read.
                files = list(scan_staged_tree(staged).files)
            elif self._inventory:
                files = [Path(e.get("path", "")) for e in self._inventory]
            else:
                files = []
            planned = list_planned_checks(files)
            # Clear existing rows; the header summary is updated below.
            for i in reversed(range(self._auto_body.count())):
                item = self._auto_body.takeAt(i)
                w = item.widget() if item is not None else None
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
            if not files:
                self._finding_keys = []
                if (
                    self._inventory is not None
                    and len(self._inventory) == 0
                    and self._metadata is not None
                ):
                    ph = make_small_body_label(t("detail.auto_checks.no_files_in_dataverse"))
                    # A measured zero, not a placeholder — name it (2026-10-02 P2).
                    self._set_auto_summary(t("detail.auto_checks.no_file_checks"))
                else:
                    ph = make_small_body_label(t("detail.auto_checks.no_file_list"))
                    self._set_auto_summary(t("detail.auto_checks.not_run"))
                self._auto_body.addWidget(ph)
                return
            # Count will_run
            will = sum(1 for p in planned if p.get("will_run"))
            builders: list[Callable[[], None]] = []
            if self._report is not None:
                # Dataset-level results with FULL messages (no truncation);
                # per-file results are in the manifest tree.
                all_results = list(self._report.dataset_checks) + [
                    c for f in self._report.files for c in f.checks
                ]
                summary = summarize(all_results)
                total_checks = (
                    summary["passed"]
                    + summary["failed-warning"]
                    + summary["failed-error"]
                    + summary["skipped"]
                )
                base = t(
                    "detail.auto_checks.summary_counts",
                    passed=summary["passed"],
                    total=total_checks,
                )
                detail = t(
                    "detail.auto_checks.summary_breakdown",
                    warnings=summary["failed-warning"],
                    errors=summary["failed-error"],
                    skipped=summary["skipped"],
                )
                self._auto_summary_detail = detail
                self._set_auto_summary(base)
                # The one-line summary is N/M; the full breakdown and the
                # resolved roll-up stay reachable in the tooltip.
                self._auto_summary.setToolTip(base + " · " + detail)
                from engine.status import classify

                # Findings carry a stable disposition key (dv-32x): failed
                # rows get an inline disposition combo; passes/skips don't.
                finding_keys: list[str] = []
                for c in self._report.dataset_checks:
                    if c.check_id.startswith("sensitivity."):
                        # The sensitivity questions get their own row below
                        # (score chip + evidence drawer). A generic row here
                        # listed every question twice (dv-gckw).
                        continue
                    kind = classify(c)
                    key = (
                        finding_key(c.check_id, "", c.message)
                        if kind in ("failed-error", "failed-warning")
                        else ""
                    )
                    if key:
                        finding_keys.append(key)
                    detail_lines = None
                    if c.check_id == "metadata.readme_sections":
                        secs = (c.details or {}).get("sections")
                        if isinstance(secs, list):
                            detail_lines = [
                                (
                                    str(s.get("label") or s.get("id") or ""),
                                    bool(s.get("found")),
                                )
                                for s in secs
                                if isinstance(s, dict)
                            ]
                    builders.append(self._dataset_check_row_builder(c, key, detail_lines))
                self._finding_keys = finding_keys
                self._refresh_finding_summary()
                builders.append(self._add_sensitivity_rows)
                if not self._report.dataset_checks:
                    builders.append(self._append_all_passed_row)
            else:
                # Only checks that will actually run for this dataset's
                # files (checks with no matching files are not listed).
                self._finding_keys = []
                self._set_auto_summary(t("detail.auto_checks.will_run", count=will))
                if not will:
                    ph = make_small_body_label(t("detail.auto_checks.no_matching_checks"))
                    self._auto_body.addWidget(ph)
                for p in planned:
                    # Only dataset-scoped checks belong to this section;
                    # per-file checks are listed by File checks instead.
                    if p.get("scope", "file") != "dataset":
                        continue
                    if not p.get("will_run"):
                        continue
                    builders.append(self._planned_row_builder(p))
            self._schedule_auto_rows(builders)
        except Exception:
            pass

    # -- deferred row construction (dv-vhvm) --------------------------------

    def _dataset_check_row_builder(
        self, result: Any, key: str, detail_lines: list[tuple[str, bool]] | None
    ) -> Callable[[], None]:
        """Return a thunk that appends one dataset-level check row."""

        def _build() -> None:
            from engine.status import classify, is_skipped

            row = self._auto_row(
                check_title(result.check_id),
                check_summary(result),
                result.passed,
                result.level,
                disposition_key=key,
                detail_lines=detail_lines,
                skipped=is_skipped(result),
            )
            row.setProperty("auto_class", classify(result))
            try:
                from ui.checks_tree import format_details_tooltip

                row.setToolTip(format_details_tooltip(result))
            except Exception:
                pass
            self._auto_body.addWidget(row)

        return _build

    def _planned_row_builder(self, planned: dict[str, Any]) -> Callable[[], None]:
        """Return a thunk that appends one planned (not-yet-run) check row."""

        def _build() -> None:
            # lib_map check
            lib_map = {
                "format.spss": "pyreadstat",
                "format.stata": "pyreadstat",
                "format.sas": "pyreadstat",
                "format.netcdf": "netCDF4",
                "format.hdf5": "h5py",
                "format.tiff": "tifffile",
                "format.images": "Pillow",
                "format.pdf": "pypdf",
                "format.xml": "lxml",
                "format.xlsx": "openpyxl",
            }
            pip_pkg = lib_map.get(planned["check_id"], "")
            missing = False
            if pip_pkg:
                try:
                    __import__(pip_pkg if pip_pkg != "Pillow" else "PIL")
                except ImportError:
                    missing = True
            applies = t(
                "detail.auto_checks.will_run_applies",
                file_types=planned.get("file_types") or t("common.em_dash"),
            )
            # dv-dcd: name the check, explain what it will look at, and say
            # plainly when its optional library is absent.
            if missing:
                row = self._auto_row(
                    check_title(planned["check_id"]),
                    t(
                        "detail.auto_checks.missing_detail",
                        applies=applies,
                        package=pip_pkg,
                    ),
                    False,
                    "warning",
                    badge=t("detail.auto_checks.badge_missing"),
                )
            else:
                row = self._auto_row(
                    check_title(planned["check_id"]),
                    applies,
                    True,
                    "info",
                    badge=t("detail.auto_checks.will_run_badge"),
                )
            row.setToolTip(applies)
            # A planned row is not a finding yet — a severity filter folds
            # it away (dv-bph).
            row.setProperty("auto_class", "planned")
            self._auto_body.addWidget(row)

        return _build

    def _append_all_passed_row(self) -> None:
        """Append the quiet "all passed" line (no dataset-level results)."""
        ok = QLabel(t("detail.auto_checks.all_passed"))
        ok.setObjectName("AccentSM")
        self._auto_body.addWidget(ok)

    def _schedule_auto_rows(self, builders: list[Callable[[], None]]) -> None:
        """Run the row builders after the next event-loop turn (dv-vhvm).

        The summary is already on screen; the bodies fill in one turn later.
        Two guards keep a stale build harmless: a generation token (a newer
        refresh has already cleared the body) and an owned timer (the page
        may be gone before the turn arrives, dv-qwr8).
        """
        token = int(getattr(self, "_auto_build_token", 0)) + 1
        self._auto_build_token = token
        if not builders:
            self._run_auto_rows(builders, token)
            return
        self._owned_timer(0, lambda: self._run_auto_rows(builders, token))

    def _run_auto_rows(self, builders: list[Callable[[], None]], token: int) -> None:
        """Build the deferred rows, then apply the filter and a11y pass."""
        if token != int(getattr(self, "_auto_build_token", 0)):
            return
        try:
            for build in builders:
                if token != int(getattr(self, "_auto_build_token", 0)):
                    return
                build()
            self._apply_auto_filter()
            try:
                selectable_labels(self._auto_card)
            except Exception:
                pass
        except Exception:
            pass

    def _sensitivity_rows(self) -> list[Any]:
        """Return the sensitivity results in the current report, in question order."""
        if self._report is None:
            return []
        order = [
            "sensitivity.human-participants",
            "sensitivity.indigenous-data",
            "sensitivity.restricted-terms",
            "sensitivity.embargoed-files",
            "sensitivity.consent-reb",
            "sensitivity.identifier-risk",
        ]
        by_id = {c.check_id: c for c in self._report.dataset_checks}
        return [by_id[cid] for cid in order if cid in by_id]

    def _add_sensitivity_rows(self) -> None:
        """Append the five sensitivity assessment rows to the Auto-Checks card.

        Each row is a normal ``QFrame#AutoCheckRow`` with a combined score
        chip, a kit icon-button expander, and an inline disposition combo.
        Hidden follow-ups (band is None) are not displayed (dv-6z9t.7).
        """
        for c in self._sensitivity_rows():
            if getattr(c, "band", None) is None:
                continue  # not raised: hidden, never shown
            row = self._sensitivity_row(c)
            if getattr(self, "_sensitivity_anchor", None) is None:
                # The verdict chip scrolls here (dv-05ku): the first shown
                # question is the block's anchor.
                self._sensitivity_anchor = row
            self._auto_body.addWidget(row)

    def _sensitivity_row(self, result: Any) -> QFrame:
        """One sensitivity assessment row, in the shared check-row format.

        Built by the same ``_auto_row`` as every other check: icon, title and
        summary, then the disposition (and its Note), the evidence expander
        and the verdict chip - the same order and controls a metadata row
        uses (dv-gckw).
        """
        from engine.status import classify

        band = str(getattr(result, "band", "") or "")
        score = getattr(result, "score", None)
        basis = getattr(result, "basis", None)
        band_label = {
            "likely-no": t("detail.sensitivity.band_likely_no"),
            "maybe": t("detail.sensitivity.band_maybe"),
            "likely-yes": t("detail.sensitivity.band_likely_yes"),
            "not-scanned": t("detail.sensitivity.band_not_scanned"),
            "incomplete": t("detail.sensitivity.band_incomplete"),
        }.get(band, band)
        if result.check_id in ("sensitivity.restricted-terms", "sensitivity.embargoed-files"):
            # These two are gates, not scores: they read Complete / Review /
            # Incomplete from the files and the terms of access, so the chip
            # carries the verdict alone (dv-be01).
            chip = {
                "likely-no": t("detail.sensitivity.complete"),
                "maybe": t("detail.sensitivity.review"),
                "incomplete": t("detail.sensitivity.band_incomplete"),
            }.get(band, band_label)
        else:
            chip = (
                t("detail.sensitivity.chip", score=score, band=band_label)
                if score is not None
                else band_label
            )
        key = finding_key(result.check_id, "", result_message(result))
        kind = classify(result)
        row = self._auto_row(
            check_title(result.check_id),
            check_summary(result),
            result.passed,
            result.level,
            badge=chip,
            disposition_key=key,
            drawer_lines=[
                f"{e.get('indicator', '')} · {e.get('source', '')} · {e.get('weight', '')}"
                for e in ((getattr(result, "details", None) or {}).get("evidence") or [])
                if isinstance(e, dict)
            ],
            skipped=kind == "skipped",
        )
        row.setProperty("auto_class", kind)
        if basis is not None:
            row.setToolTip(t("detail.sensitivity.basis", basis=basis))
        return row

    def _set_status(self, msg: str, tone: str = "info") -> None:
        """Route status messages to the compact StatusWidget (dv-3d0.4).

        The old general message strip is gone; the chip now carries all
        feedback. tone: info (quiet) | success | error.
        """
        text = str(msg or "")
        if not text:
            widget = getattr(self, "_status_widget", None)
            if widget is not None:
                widget.clear()
            return

        widget = getattr(self, "_status_widget", None)
        if widget is None:
            return

        if tone == "success":
            widget.set_complete(text, self._status_context())
        elif tone == "error":
            widget.set_error(text, self._status_context())
        else:
            # Info tone: show as a running/informational state without a bar
            widget.set_running(text, self._status_context(), fraction=None)

    @staticmethod
    def _dress_pill(
        pill: QLabel,
        text: str,
        label: str,
        *,
        background: str | None = None,
        foreground: str | None = None,
        border: str | None = None,
    ) -> None:
        """Re-dress a status pill in the badge face its label wears.

        The kit builds the badge; when the words change, the face comes
        from the kit too - so the pill cannot end up wearing a
        different face from the one it started with. Explicit theme roles
        cover states (such as an unreadable probe) that have no label face.
        """
        set_badge_label(
            pill,
            text,
            label=label,
            background=background,
            foreground=foreground,
            border=border,
        )

    def _status_context(self) -> str:
        """No count detail: the status line owns one full-width message.

        A bare ``n/N`` beside the message was the leftover ``20/20`` element
        users kept seeing (dv-4dg5); counts already live in the metadata and
        file cards.
        """
        return ""

    def _refresh_rail_counts(self, summary: Any = None) -> None:
        """Feed the rail's result pills from every check family (dv-gfx.14).

        Metadata, dataset-level and per-file results all count towards the
        dataset's passed/warning totals — a check is a check, whichever
        section it was printed in. This also runs after a metadata load, so
        the pills are never zero while completeness is already known.
        """
        rail = getattr(self, "_rail", None)
        if rail is None:
            return
        totals = {"passed": 0, "failed-warning": 0, "failed-error": 0}
        report = getattr(self, "_report", None)
        if report is not None:
            from engine.status import summarize

            merged = summarize(
                list(getattr(report, "dataset_checks", []) or [])
                + [c for f in (getattr(report, "files", []) or []) for c in (f.checks or [])]
            )
            for key in totals:
                totals[key] += int(merged.get(key, 0) or 0)
        # Metadata completeness: complete rows pass, incomplete rows warn.
        for row in getattr(self, "_meta_results", []) or []:
            if not isinstance(row, dict):
                continue
            if row.get("status") == "complete":
                totals["passed"] += 1
            elif row.get("status") == "incomplete":
                totals["failed-warning"] += 1
        if report is None and not totals["passed"] and not totals["failed-warning"]:
            rail.set_nav_counts()
            return
        if summary is not None:
            # An explicit summary is the authority when a caller passes one.
            for key in totals:
                if key in summary:
                    totals[key] = int(summary.get(key, 0) or 0)
        rail.set_nav_counts(
            passed=totals["passed"],
            warnings=totals["failed-warning"],
            errors=totals["failed-error"],
        )

    def _show_status_running(
        self, title: str, detail: str = "", fraction: float | None = None
    ) -> None:
        """Show the compact widget mid-work (dv-gfx.3)."""
        widget = getattr(self, "_status_widget", None)
        if widget is not None:
            widget.set_running(title, detail, fraction)

    def _show_status_complete(self, title: str, detail: str = "") -> None:
        widget = getattr(self, "_status_widget", None)
        if widget is not None:
            widget.set_complete(title, detail or self._status_context())

    def _show_status_error(self, title: str, detail: str = "") -> None:
        widget = getattr(self, "_status_widget", None)
        if widget is not None:
            widget.set_error(title, detail)

    def _build_verdict_card(self) -> QFrame:
        """Readiness banner (dv-6nv): one synthesized answer, top of page."""
        from ui.icons import icon as _icon

        card = QFrame()
        card.setObjectName("VerdictCard")
        lay = QHBoxLayout(card)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)
        self._verdict_icon = QLabel()
        try:
            self._verdict_icon.setPixmap(_icon("circle-dashed", color=TEXT_MUTED).pixmap(18, 18))
        except Exception:
            pass
        lay.addWidget(self._verdict_icon)
        self._verdict_label = QLabel(t("detail.verdict.level_unreviewed"))
        self._verdict_label.setObjectName("LabelStrongSM")
        self._verdict_label.setTextFormat(Qt.TextFormat.RichText)
        self._verdict_label.setWordWrap(True)
        lay.addWidget(self._verdict_label)
        # The action chips (required/recommended changes) are the right-hand
        # content; no extra stretch, so they sit next to the label.
        self._verdict_chips = QHBoxLayout()
        self._verdict_chips.setSpacing(6)
        lay.addLayout(self._verdict_chips, 1)
        card.setToolTip(t("detail.verdict.banner_tip"))
        return card

    def _refresh_verdict(self) -> None:
        """Recompute + paint the readiness banner from in-memory state."""
        try:
            from engine.verdict import assess
            from ui.icons import icon as _icon

            verdict = assess(
                self._report,
                self._completeness_full,
                self._dispositions_map(),
                self._sensitivity_verdict_state(),
            )
            faces = {
                "ready": (SURFACE_TINT, STATE_SUCCESS_GRAPHIC, TEXT_SUCCESS, "check"),
                "revisions": (SURFACE_TINT, STATE_WARNING_GRAPHIC, TEXT_AMBER, "octagon-alert"),
                "blocked": (STATE_ERROR_BG, STATE_ERROR_BORDER, TEXT_DANGER, "octagon-x"),
                "unreviewed": (SURFACE_SUBTLE, BORDER_SUBTLE, TEXT_MUTED, "circle-dashed"),
            }
            face_roles = {
                "ready": ("SURFACE_TINT", "STATE_SUCCESS_GRAPHIC"),
                "revisions": ("SURFACE_TINT", "STATE_WARNING_GRAPHIC"),
                "blocked": ("STATE_ERROR_BG", "STATE_ERROR_BORDER"),
                "unreviewed": ("SURFACE_SUBTLE", "BORDER_SUBTLE"),
            }
            _bg, _border, ink, icon_name = faces.get(verdict.level, faces["unreviewed"])
            bg_role, border_role = face_roles.get(verdict.level, face_roles["unreviewed"])
            set_sheet(
                self._verdict_card,
                "surface_frame",
                bg_role,
                border_role,
                selector="QFrame#VerdictCard",
            )
            try:
                self._verdict_icon.setPixmap(_icon(icon_name, color=ink).pixmap(18, 18))
            except Exception:
                pass
            # The label is body ink, not the state colour: the state reads
            # from the border and the mark, and coloured label text on the
            # tint measured 4.31:1 (ready) and 4.23:1 (revisions) against
            # the 4.5:1 floor. Body ink on the same tints is 13-15:1.
            self._verdict_label.setText(
                t(_VERDICT_LEVEL_KEYS.get(verdict.level, "detail.verdict.level_unreviewed"))
            )
            while self._verdict_chips.count():
                item = self._verdict_chips.takeAt(0)
                w = item.widget() if item is not None else None
                if w is not None:
                    w.hide()  # never paint at the old geometry while pending deletion
                    w.setParent(None)  # unparent now; deleteLater is async
                    w.deleteLater()
            chips: list[QWidget] = []
            for reason in verdict.reasons:
                key = _VERDICT_REASON_KEYS.get(reason.key)
                if not key:
                    continue
                chip = make_action_button(t(key, count=reason.count), kind="chip", size="sm")
                chip.setToolTip(t("detail.verdict.banner_tip"))
                chip.clicked.connect(lambda _c=False, tgt=reason.target: self._on_verdict_chip(tgt))
                self._verdict_chips.addWidget(chip)
                chips.append(chip)
            # The unified status element shows the required/recommended
            # actions once the run is over, with the bar folded away
            # (2026-11-24).
            status = getattr(self, "_status_widget", None)
            if status is not None:
                status.set_chips(chips)
                status._bar.hide()
        except Exception:
            pass

    def _on_verdict_chip(self, target: str) -> None:
        """Navigate to the card that owns a selected reason chip."""
        try:
            if target == "respond":
                self._show_response_page()
            elif target == "sensitivity_rows":
                # The sensitivity questions live in the Dataset checks card:
                # show that page, then scroll to the block (dv-05ku).
                self._show_review_page()
                self._goto_section_attr(getattr(self, "_sensitivity_anchor", None))
            elif target:
                self._goto_section(target)
        except Exception:
            pass


_VERDICT_REASON_KEYS = {
    "required-missing": "detail.verdict.reason_required",
    "optional-missing": "detail.verdict.reason_optional",
    "errors": "detail.verdict.reason_errors",
    "warnings": "detail.verdict.reason_warnings",
    "sensitivity": "detail.verdict.reason_sensitivity",
}

_VERDICT_LEVEL_KEYS = {
    "ready": "detail.verdict.level_ready",
    "revisions": "detail.verdict.level_revisions",
    "blocked": "detail.verdict.level_blocked",
    "unreviewed": "detail.verdict.level_unreviewed",
}
