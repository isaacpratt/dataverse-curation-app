"""Confirmation modal for changing the workspace folder (dv-9vd4, dv-zj23).

After the curator picks a new workspace folder in Settings, this dialog
names both folders (with ``~`` shorthand) and offers three exact choices:
Keep in old folder (switch only), Copy to new folder, Move to new folder,
plus Cancel.  A risky target blocks or warns before anything switches, a
collision policy (default: keep both) handles existing files at the
destination, and any copy/move failure turns the same dialog into an
inline summary (counts, failed files, reasons) instead of switching.

The dialog renders through the shared ``AppDialog`` shell (dv-hb00), and
since the dv-zj23 reskin Copy/Move run on a worker thread so a large
transfer never freezes the GUI: the choice buttons disable while it runs,
the footer shows a running caption (``run_relocation`` cannot report a
copied/total count), and the result lands in the same inline-summary path
as before.  ``choose(..., wait=True)`` stays synchronous for tests and
embedders; the GUI buttons pass ``wait=False`` to run on the worker.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from curation.workspace import (
    DEFAULT_COLLISION_POLICY,
    CollisionPolicy,
    RelocationAction,
    RelocationResult,
    TargetAssessment,
    assess_target,
    run_relocation,
)
from ui.i18n import t
from ui.icons import icon_label
from ui.support_bundle import tilde_path
from ui.theme import STATE_ERROR_GRAPHIC, STATE_WARNING_GRAPHIC
from ui.widgets import AppDialog, make_caption_label, make_combo, make_field_label
from ui.workers import register_worker

_MAX_LINES = 12


@dataclass(frozen=True)
class WorkspaceChangeOutcome:
    """What the dialog decided; ``changed`` is True only when to switch."""

    action: RelocationAction | None
    policy: CollisionPolicy
    result: RelocationResult | None = None
    changed: bool = False


def _selectable(label: QLabel) -> QLabel:
    label.setWordWrap(True)
    label.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByMouse
        | Qt.TextInteractionFlag.TextSelectableByKeyboard
    )
    return label


def summary_text(result: RelocationResult) -> str:
    """Plain-text inline summary of a failed (or partly failed) relocation."""
    lines: list[str] = [t("settings.workspace_change.summary_heading"), ""]
    if result.fatal:
        lines.append(t("settings.workspace_change.summary_fatal", error=result.fatal))
    else:
        lines.append(
            t(
                "settings.workspace_change.summary_counts",
                copied=result.copied,
                renamed=result.renamed,
                overwritten=result.overwritten,
                skipped=result.skipped,
                failed=result.failed,
            )
        )
    failures = result.failures
    if failures:
        lines.append(t("settings.workspace_change.summary_failed_heading"))
        for item in failures[:_MAX_LINES]:
            lines.append(
                "• "
                + t(
                    "settings.workspace_change.summary_failed_line",
                    path=tilde_path(item.relative),
                    error=item.error,
                )
            )
        if len(failures) > _MAX_LINES:
            lines.append(
                t("settings.workspace_change.summary_more", count=len(failures) - _MAX_LINES)
            )
    if result.errors:
        lines.append(t("settings.workspace_change.summary_errors_heading"))
        for error in result.errors[:_MAX_LINES]:
            lines.append(f"• {error}")
        if len(result.errors) > _MAX_LINES:
            lines.append(
                t(
                    "settings.workspace_change.summary_more",
                    count=len(result.errors) - _MAX_LINES,
                )
            )
    if result.source_removed:
        lines.append(t("settings.workspace_change.summary_old_removed"))
    else:
        lines.append(t("settings.workspace_change.summary_old_kept"))
    if result.excluded:
        names = ", ".join(str(item) for item in result.excluded)
        lines.append(t("settings.workspace_change.summary_excluded", names=names))
    return "\n".join(lines)


class RelocationWorker(QThread):
    """Run a copy/move off the GUI thread (dv-zj23).

    Follows ``DownloadWorker``: registered with ``ui.workers`` so the
    process can stop it at teardown, and ``run`` calls the module-level
    ``run_relocation`` (the hook the tests monkeypatch) with its
    ``isInterruptionRequested`` so a quitting app stops a long copy/move
    between files instead of destroying a live thread.  The transfer
    core lives in Qt-free ``curation.workspace``, so nothing here leans
    on the GUI thread.
    """

    finished = Signal(object)

    def __init__(
        self,
        source: Path,
        target: Path,
        action: RelocationAction,
        policy: CollisionPolicy,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        register_worker(self)
        self._source = Path(source)
        self._target = Path(target)
        self._action = action
        self._policy = policy

    def run(self) -> None:
        try:
            result = run_relocation(
                self._source,
                self._target,
                self._action,
                self._policy,
                is_cancelled=self.isInterruptionRequested,
            )
        except Exception as exc:
            result = RelocationResult(
                action=self._action,
                source=self._source,
                target=self._target,
                policy=self._policy,
                fatal=f"{type(exc).__name__}: {exc}",
            )
        self.finished.emit(result)


class WorkspaceRelocationDialog(AppDialog):
    """Ask Keep / Copy / Move for a workspace change; show failures inline."""

    def __init__(
        self,
        parent: QWidget | None,
        source: Path,
        target: Path,
        assessment: TargetAssessment | None = None,
    ) -> None:
        self._target = Path(target)
        assessment = assessment or assess_target(Path(source), self._target)
        super().__init__(
            parent,
            title=t("settings.workspace_change.title"),
            desc=t(
                "settings.workspace_change.intro",
                old=tilde_path(assessment.source),
                new=tilde_path(assessment.target),
            ),
            width="wide",
        )
        self.setWindowTitle(t("settings.workspace_change.title"))
        self.assessment = assessment
        self.outcome = WorkspaceChangeOutcome(
            action=None, policy=DEFAULT_COLLISION_POLICY, changed=False
        )
        # The intro travels in the shell header, under the title.
        self.intro_label = self.desc_label
        self._worker: RelocationWorker | None = None
        self._running_action: RelocationAction | None = None
        self._running_policy: CollisionPolicy | None = None

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self._build_icon(layout)
        self._build_captions(layout)
        self._build_notes(layout)
        self._build_collision_row(layout)
        self._build_summary(layout)
        self.set_body(body)

        self._build_footer()
        self._apply_assessment()

    # ------------------------------------------------------------- building
    def _build_icon(self, layout: QVBoxLayout) -> None:
        """Lead with the same blocked/warning cue the old header had."""
        icon_name = "octagon-x" if self.assessment.blocked else "triangle-alert"
        color = STATE_ERROR_GRAPHIC if self.assessment.blocked else STATE_WARNING_GRAPHIC
        try:
            glyph = icon_label(icon_name, size=18, color=color)
        except Exception:
            glyph = None
        if glyph is not None:
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(glyph)
            row.addStretch(1)
            layout.addLayout(row)

    def _build_captions(self, layout: QVBoxLayout) -> None:
        layout.addWidget(make_caption_label(t("settings.workspace_change.keep_caption")))
        layout.addWidget(make_caption_label(t("settings.workspace_change.copy_move_caption")))
        layout.addWidget(make_caption_label(t("settings.workspace_change.state_note")))

    def _build_notes(self, layout: QVBoxLayout) -> None:
        self.blocked_label = _selectable(QLabel())
        self.blocked_label.hide()
        layout.addWidget(self.blocked_label)
        self.copy_blocked_label = _selectable(QLabel())
        self.copy_blocked_label.hide()
        layout.addWidget(self.copy_blocked_label)
        self.warnings_label = _selectable(QLabel())
        self.warnings_label.hide()
        layout.addWidget(self.warnings_label)

    def _build_collision_row(self, layout: QVBoxLayout) -> None:
        self.collision_row = QHBoxLayout()
        self.collision_row.setSpacing(8)
        self.collision_label = make_field_label(
            t(
                "settings.workspace_change.collisions_heading",
                count=self.assessment.existing_files,
            ),
            wrap=False,
        )
        self.collision_combo = make_combo(
            [
                (t("settings.workspace_change.collision_skip"), CollisionPolicy.SKIP.value),
                (t("settings.workspace_change.collision_rename"), CollisionPolicy.RENAME.value),
                (
                    t("settings.workspace_change.collision_overwrite"),
                    CollisionPolicy.OVERWRITE.value,
                ),
            ]
        )
        rename_index = self.collision_combo.findData(DEFAULT_COLLISION_POLICY.value)
        if rename_index >= 0:
            self.collision_combo.setCurrentIndex(rename_index)
        self.collision_row.addWidget(self.collision_label, 1)
        self.collision_row.addWidget(self.collision_combo, 0)
        layout.addLayout(self.collision_row)

    def _build_summary(self, layout: QVBoxLayout) -> None:
        self.summary_label = _selectable(QLabel())
        self.summary_label.setObjectName("DangerSM")
        self.summary_label.hide()
        layout.addWidget(self.summary_label)

    def _choose_async(self, action: RelocationAction) -> None:
        """Footer hook: run the choice on a worker (mypy-clean ``on_click``)."""
        self.choose(action, wait=False)

    def _build_footer(self) -> None:
        # Secondary actions first, the primary (Copy) last, per the shell.
        self.keep_btn = self.add_footer_action(
            t("settings.workspace_change.keep"),
            kind="secondary",
            on_click=lambda: self._choose_async(RelocationAction.KEEP),
        )
        self.move_btn = self.add_footer_action(
            t("settings.workspace_change.move"),
            kind="secondary",
            on_click=lambda: self._choose_async(RelocationAction.MOVE),
        )
        self.cancel_btn = self.add_footer_action(
            t("settings.workspace_change.cancel"),
            kind="secondary",
            default=True,
            on_click=self.reject,
        )
        self.copy_btn = self.add_footer_action(
            t("settings.workspace_change.copy"),
            kind="primary",
            on_click=lambda: self._choose_async(RelocationAction.COPY),
        )

    def _apply_assessment(self) -> None:
        assessment = self.assessment
        if assessment.reasons:
            lines = [t("settings.workspace_change.blocked_heading")]
            lines += [f"• {reason}" for reason in assessment.reasons]
            lines.append(t("settings.workspace_change.blocked_note"))
            self.blocked_label.setText("\n".join(lines))
            self.blocked_label.show()
            for button in (self.keep_btn, self.copy_btn, self.move_btn):
                button.setEnabled(False)
        if assessment.copy_blockers:
            lines = [t("settings.workspace_change.copy_blocked_heading")]
            lines += [f"• {reason}" for reason in assessment.copy_blockers]
            self.copy_blocked_label.setText("\n".join(lines))
            self.copy_blocked_label.show()
            for button in (self.copy_btn, self.move_btn):
                button.setEnabled(False)
        if assessment.warnings:
            lines = [t("settings.workspace_change.warnings_heading")]
            lines += [f"• {warning}" for warning in assessment.warnings]
            self.warnings_label.setText("\n".join(lines))
            self.warnings_label.show()
        if assessment.existing_files <= 0 or not assessment.can_copy:
            self.collision_label.hide()
            self.collision_combo.hide()
            self.collision_row.setEnabled(False)

    # -------------------------------------------------------------- actions
    def selected_policy(self) -> CollisionPolicy:
        data = self.collision_combo.currentData()
        try:
            return CollisionPolicy(str(data))
        except ValueError:
            return DEFAULT_COLLISION_POLICY

    def choose(self, action: RelocationAction, *, wait: bool = True) -> WorkspaceChangeOutcome:
        """Apply one of the three choices (called by buttons and tests).

        ``wait`` keeps the transfer on the calling thread and returns the
        finished outcome in the same call — how the tests drive the
        dialog.  The GUI buttons pass ``wait=False`` so Copy/Move run on a
        worker and this returns while the transfer is still running, with
        the result arriving on :meth:`_on_transfer_done`.
        """
        policy = self.selected_policy()
        if action is RelocationAction.KEEP:
            self.outcome = WorkspaceChangeOutcome(action=action, policy=policy, changed=True)
            self.accept()
            return self.outcome
        if self.assessment.blocked or not self.assessment.can_copy:
            return self.outcome
        if wait:
            result = run_relocation(self.assessment.source, self.assessment.target, action, policy)
            return self._finish_transfer(action, policy, result)
        return self._begin_transfer(action, policy)

    def _begin_transfer(
        self, action: RelocationAction, policy: CollisionPolicy
    ) -> WorkspaceChangeOutcome:
        """Start Copy/Move on a worker; the choice row locks until it lands."""
        self._running_action = action
        self._running_policy = policy
        self._set_running(True)
        worker = RelocationWorker(
            self.assessment.source, self.assessment.target, action, policy, self
        )
        worker.finished.connect(self._on_transfer_done)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()
        return self.outcome

    def _finish_transfer(
        self,
        action: RelocationAction | None,
        policy: CollisionPolicy | None,
        result: RelocationResult,
    ) -> WorkspaceChangeOutcome:
        """Apply a finished transfer: outcome, then accept or show summary."""
        outcome = WorkspaceChangeOutcome(
            action=action,
            policy=policy or DEFAULT_COLLISION_POLICY,
            result=result,
            changed=result.ok,
        )
        self.outcome = outcome
        if result.cancelled:
            # App teardown stopped the transfer mid-run (stop_all_workers):
            # nothing switched and nothing failed, so neither accept nor
            # summarize — the dialog closes with the process as-is.
            return outcome
        if result.ok:
            self.accept()
        else:
            self.show_summary(result)
        return outcome

    def _on_transfer_done(self, result: RelocationResult) -> None:
        """Unlock the dialog and apply the finished outcome."""
        action = self._running_action
        policy = self._running_policy
        self._worker = None
        self._set_running(False)
        self._finish_transfer(action, policy, result)

    def _set_running(self, running: bool) -> None:
        """Lock/unlock every action while a transfer is in flight."""
        for button in (self.keep_btn, self.copy_btn, self.move_btn, self.cancel_btn):
            button.setEnabled(not running)
        self.collision_row.setEnabled(not running)
        if running:
            self.set_footer_hint(t("settings.workspace_change.running"))
        elif self._hint is not None:
            self._hint.deleteLater()
            self._hint = None

    def _running(self) -> bool:
        worker = self._worker
        return worker is not None and worker.isRunning()

    def reject(self) -> None:
        """No dismissal while a transfer runs — let it finish, then close."""
        if self._running():
            return
        super().reject()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._running():
            event.ignore()
            return
        super().closeEvent(event)

    def show_summary(self, result: RelocationResult) -> None:
        """Fill the inline failure summary and lock the dialog to Close."""
        self.summary_label.setText(summary_text(result))
        self.summary_label.show()
        self.summary_label.adjustSize()
        for button in (self.keep_btn, self.copy_btn, self.move_btn):
            button.setEnabled(False)
        self.collision_row.setEnabled(False)
        self.cancel_btn.setText(t("settings.workspace_change.close"))
        self.cancel_btn.setDefault(True)


def ask_workspace_change(
    parent: QWidget | None, source: Path, target: Path
) -> WorkspaceChangeOutcome:
    """Show the modal and return its outcome (cancelled when dismissed)."""
    dialog = WorkspaceRelocationDialog(parent, source, target)
    dialog.exec()
    return dialog.outcome
