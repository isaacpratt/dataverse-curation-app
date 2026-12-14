"""The Response page: the findings composer, the letter and the export."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QFrame,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ui import dialogs
from ui.dataset.response_composer import ResponseComposer
from ui.dataset.state import DetailState
from ui.i18n import t
from ui.widgets import set_sheet


class ResponseSection(DetailState):
    """The Response page: the findings composer, the letter and the export."""

    def _build_response_page(self) -> QWidget:
        # Scroll-wrapped so the page's own minimum stays small: the stacked
        # layout takes the max of all page minimums, and the editors below
        # (240 + 280 px) used to force the main window taller on first open.
        outer = QWidget()
        outer.setObjectName("DetailResponsePage")
        outer_lay = QVBoxLayout(outer)
        outer_lay.setContentsMargins(0, 0, 0, 0)
        outer_lay.setSpacing(0)
        scroll = QScrollArea()
        scroll.setObjectName("DetailResponseScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        # The page surface shows behind the response page, so its lane takes
        # the page colour rather than the card default (dv-nvt4).
        set_sheet(
            scroll,
            "scrollbar_surface",
            "QScrollArea#DetailResponseScroll",
            "SURFACE_PAGE",
        )
        outer_lay.addWidget(scroll)
        page = QWidget()
        page.setObjectName("DetailResponseInner")
        scroll.setWidget(page)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 12, 24, 24)
        lay.setSpacing(12)

        # The composer owns both columns: the letter on the left and the
        # finding cards (with their switches and order) on the right. Its
        # header carries the counts, so the page adds no separate summary.
        self._response_composer = ResponseComposer()
        self._response_composer.edited.connect(self._on_response_edited)
        self._response_composer.changed.connect(self._on_response_changed)
        self._response_composer.copy_requested.connect(self._on_response_copy)
        self._response_composer.export_requested.connect(self._on_response_export)
        self._response_composer.regenerate_requested.connect(
            lambda: self._refresh_response(force=True)
        )
        lay.addWidget(self._response_composer)

        # Assessment Action (moved from the review-page sidebar): the
        # response workflow reads left-to-right, top-to-bottom —
        # checklist → draft → decision — so the commit step lives here.
        self._assessment_card = self._build_assessment_card()
        lay.addWidget(self._assessment_card)
        lay.addStretch(1)
        return outer

    def _show_review_page(self) -> None:
        try:
            self._pages.setUpdatesEnabled(False)
            try:
                self._pages.setCurrentIndex(0)
            finally:
                self._pages.setUpdatesEnabled(True)
                self._pages.update()
            self._in_response = False
            self._rail.set_active_step("dataset_checks")
        except Exception:
            pass
        self._refresh_workflow()
        try:
            self._sync_sidebar()
        except Exception:
            pass
        self._emit_location("review")

    def _show_response_page(self) -> None:
        # The swap is one painted frame: without the suspend the stack shows
        # the new page's unpainted first frame for a moment (dv-34xr).
        try:
            self._pages.setUpdatesEnabled(False)
            try:
                self._pages.setCurrentIndex(1)
            finally:
                self._pages.setUpdatesEnabled(True)
                self._pages.update()
            self._in_response = True
            self._refresh_response()
        except Exception:
            pass
        try:
            self._rail.set_active_step("response")
        except Exception:
            pass
        self._refresh_workflow()
        try:
            self._sync_sidebar()
        except Exception:
            pass
        self._emit_location("response")

    def _emit_location(self, page: str, section: str = "") -> None:
        """Announce (page, section) so the app can remember it (dv-y9ev).

        Never raises: a section that cannot announce itself must not break
        navigation.
        """
        try:
            self.locationChanged.emit(str(page), str(section or ""))
        except Exception:
            pass

    def _refresh_response(self, force: bool = False) -> None:  # noqa: C901 - grandfathered; complexity burns down as dv-hcg decomposition lands
        """Rebuild findings + draft from the current results.

        A dirty draft no longer blocks the rebuild (dv-ypxw): fresh
        findings replace the cards/order, then the curator's edits are
        reapplied by section id over them. Only ``force`` (Regenerate)
        discards edits outright.
        """
        if getattr(self, "_response_loading", False):
            return
        try:
            from curation.response_draft import build_response, order_sections
        except Exception:
            return
        if self._metadata is None:
            try:
                self._response_composer.set_waiting(True)
            except Exception:
                pass
            return
        preserved: Any = None
        if self._response_dirty and self._response_sections and not force:
            # Findings may have changed (a checks re-run): capture the
            # curator's edits now; they are reapplied by section id over
            # the fresh findings below, so the recommendations refresh
            # without silently overwriting the draft (dv-ypxw).
            try:
                preserved = self._response_composer.saved_state()
            except Exception:
                preserved = None
        try:
            ruleset = self._ruleset if isinstance(self._ruleset, dict) and self._ruleset else None
            if ruleset is None:
                from curation import review_rules as _rr

                try:
                    pool = _rr.load_rulesets()
                except Exception:
                    pool = {}
                key = "mcmaster-default"
                try:
                    from curation import metadata_check as _mc

                    key = _mc.PROFILE_TO_RULESET.get(self._profile, self._profile)
                    if key not in pool:
                        key = "mcmaster-default"
                except Exception:
                    pass
                ruleset = _rr.get_ruleset(key, pool)
                self._ruleset = ruleset
            _md, sections = build_response(
                ruleset,
                self._completeness_full or [],
                self._report,
                self._title,
                self._pid,
                dispositions=self._dispositions_map(),
            )
            # The composer persists the curator's section order per dataset;
            # the letter and the cards both follow it.
            try:
                st = self._state()
                order = st.get_response_order(self._pid) if st is not None else []
                if order:
                    sections = order_sections(sections, order)
            except Exception:
                pass
            self._response_sections = sections
            self._response_loading = True
            try:
                self._response_composer.set_data(
                    sections,
                    ruleset=ruleset or {},
                    title=self._title,
                    persistent_id=self._pid,
                )
            finally:
                self._response_loading = False
            self._response_dirty = False
            applied_preserved = False
            if preserved is not None:
                try:
                    applied_preserved = bool(self._response_composer.apply_saved_state(preserved))
                except Exception:
                    applied_preserved = False
                if applied_preserved:
                    self._response_sections = list(self._response_composer.sections())
                    self._response_dirty = True
            if not applied_preserved and not force and getattr(self, "_response_pending", False):
                # The working copy was parsed before the findings existed
                # (the page restores it at build time, which can be before
                # metadata arrives). Apply it over the fresh sections, so a
                # reopen never lands on an empty letter.
                self._response_pending = False
                self._load_working_draft()
            self._update_response_chrome()
            if force:
                # An explicit regenerate is the new baseline: a copy that
                # was still waiting (or a keystroke debounce) must not
                # resurrect the discarded text later.
                self._response_pending = False
                self._save_working_draft()
            elif applied_preserved:
                # Persist the preserved edits on the new structure, so a
                # reopen lands on the same letter (and stays dirty-aware).
                self._save_working_draft()
        except Exception:
            # A failed rebuild must not present the previous findings as
            # the current set: say so instead of leaving them standing.
            try:
                self._response_composer.set_waiting(True)
            except Exception:
                pass

    def _update_response_chrome(self) -> None:
        try:
            self._response_composer.set_dirty(bool(self._response_dirty))
        except Exception:
            pass

    def _on_response_edited(self) -> None:
        """Handle a typed letter edit: debounce a working-copy save."""
        if getattr(self, "_response_loading", False):
            return
        try:
            self._response_dirty = True
            self._response_sections = list(self._response_composer.sections())
            self._update_response_chrome()
            # Debounced auto-save of the working copy (per dataset).
            timer = getattr(self, "_response_save_timer", None)
            if timer is None:
                timer = QTimer(self)
                timer.setSingleShot(True)
                timer.setInterval(1500)
                timer.timeout.connect(self._save_working_draft)
                self._response_save_timer = timer
            timer.start()
        except Exception:
            pass

    def _on_response_changed(self) -> None:
        """Handle a switch, reorder or reset that changed the letter's structure."""
        if getattr(self, "_response_loading", False):
            return
        try:
            self._response_dirty = True
            self._response_sections = list(self._response_composer.sections())
            st = self._state()
            if st is not None:
                st.set_response_order(self._pid, self._response_composer.section_order())
            self._update_response_chrome()
            self._save_working_draft()
        except Exception:
            pass

    def _save_working_draft(self) -> None:
        """Persist the letter (Markdown) and its working state (JSON)."""
        try:
            composer = getattr(self, "_response_composer", None)
            path = self._response_draft_path()
            if composer is None or path is None:
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            text = composer.text()
            if text.strip():
                path.write_text(text, encoding="utf-8")
            state_path = self._response_state_path()
            if state_path is not None:
                state_path.write_text(
                    json.dumps(composer.saved_state(), ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
        except Exception:
            pass

    def _load_working_draft(self) -> bool:
        """Restore the saved per-dataset working copy (letter + switches)."""
        try:
            composer = getattr(self, "_response_composer", None)
            state_path = self._response_state_path()
            if composer is None or state_path is None or not state_path.exists():
                return False
            try:
                saved = json.loads(state_path.read_text(encoding="utf-8"))
            except Exception:
                return False
            if not isinstance(saved, dict):
                return False
            if not composer.sections():
                # Nothing to apply to yet: keep the copy for the first
                # build (``_refresh_response`` drains it), and never let it
                # mark the draft dirty - that flag would block that build.
                self._response_pending = True
                return False
            self._response_loading = True
            try:
                applied = composer.apply_saved_state(saved)
            finally:
                self._response_loading = False
            if not applied:
                return False
            self._response_pending = False
            self._response_sections = list(composer.sections())
            self._response_dirty = True
            self._update_response_chrome()
            return True
        except Exception:
            return False

    def _on_response_copy(self) -> None:
        try:
            from PySide6.QtWidgets import QApplication

            QApplication.clipboard().setText(self._response_composer.text())
            self._set_status(t("detail.status.response_copied"), tone="success")
        except Exception:
            pass

    def _on_response_export(self) -> None:

        text = ""
        try:
            text = self._response_composer.text()
        except Exception:
            pass
        if not text.strip():
            dialogs.show_warning(
                self,
                t("detail.header.response_tab"),
                t("detail.response.empty_export"),
            )
            return
        try:
            from PySide6.QtWidgets import QFileDialog

            try:
                self._dl_mgr.reports_dir(self._pid).mkdir(parents=True, exist_ok=True)
                start = str(self._dl_mgr.reports_dir(self._pid) / "depositor_response.md")
            except Exception:
                start = "depositor_response.md"
            path, _ = QFileDialog.getSaveFileName(
                self,
                t("detail.response.export_title"),
                start,
                t("detail.response.markdown_filter"),
                options=QFileDialog.Option.DontUseNativeDialog,
            )
        except Exception as exc:
            dialogs.show_critical(
                self,
                t("detail.header.response_tab"),
                t("detail.response.save_dialog_failed", exc=exc),
            )
            return
        if not path:
            return
        try:
            out = Path(path)
            if out.suffix.lower() != ".md":
                out = out.with_suffix(".md")
            out.write_text(text, encoding="utf-8")
        except Exception as exc:
            dialogs.show_critical(
                self,
                t("detail.header.response_tab"),
                t("detail.response.write_failed", exc=exc),
            )
            return
        self._save_working_draft()
        self._log_action(
            "response_exported",
            t("detail.status.response_saved_log", name=out.name),
            {"path": str(out)},
        )
        self._set_status(t("detail.status.response_saved", name=out.name), tone="success")

    def _response_draft_path(self) -> Path | None:
        try:
            return self._dl_mgr.dataset_dir(self._pid) / "response_draft.md"
        except Exception:
            return None

    def _response_state_path(self) -> Path | None:
        """Return the working copy's JSON path: text, paragraphs and switches."""
        try:
            return self._dl_mgr.dataset_dir(self._pid) / "response_draft.json"
        except Exception:
            return None

    def _staged_dir_or_none(self) -> Path | None:
        try:
            staged = self._dl_mgr.files_dir(self._pid)
            return staged if staged.exists() else None
        except Exception:
            return None

    def refresh_rules(self) -> None:
        """Reload rule profiles (after Review-config save) and re-evaluate."""
        try:
            from curation import metadata_check as _mc

            _mc.refresh_profiles_from_rulesets()
            combo = getattr(self, "_profile_combo", None)
            if combo is not None:
                current = self._profile
                combo.blockSignals(True)
                try:
                    combo.clear()
                    for key, info in _mc.PROFILES.items():
                        combo.addItem(info.get("label", key), key)
                    idx = combo.findData(current)
                    combo.setCurrentIndex(idx if idx >= 0 else 0)
                    self._profile = combo.currentData() or current
                finally:
                    combo.blockSignals(False)
            if self._metadata is not None:
                self._populate_completeness(self._metadata)
        except Exception:
            pass
