"""Confirmation modal for changing the workspace folder (dv-9vd4).

After the curator picks a new workspace folder in Settings, this dialog
names both folders (with ``~`` shorthand) and offers three exact choices:
Keep in old folder (switch only), Copy to new folder, Move to new folder,
plus Cancel.  A risky target blocks or warns before anything switches, a
collision policy (default: keep both) handles existing files at the
destination, and any copy/move failure turns the same dialog into an
inline summary (counts, failed files, reasons) instead of switching.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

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
from ui.theme import (
    STATE_ERROR_GRAPHIC,
    STATE_WARNING_GRAPHIC,
)
from ui.widgets import make_action_button, make_caption_label, make_combo, make_field_label

_PRIMARY_BUTTON = "PrimaryButton"
_SECONDARY_BUTTON = "SecondaryButton"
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


class WorkspaceRelocationDialog(QDialog):
    """Ask Keep / Copy / Move for a workspace change; show failures inline."""

    def __init__(
        self,
        parent: QWidget | None,
        source: Path,
        target: Path,
        assessment: TargetAssessment | None = None,
    ) -> None:
        super().__init__(parent)
        self._target = Path(target)
        self.assessment = assessment or assess_target(Path(source), self._target)
        self.outcome = WorkspaceChangeOutcome(
            action=None, policy=DEFAULT_COLLISION_POLICY, changed=False
        )
        self.setWindowTitle(t("settings.workspace_change.title"))
        self.setMinimumWidth(620)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        self._build_header(layout)
        self._build_notes(layout)
        self._build_collision_row(layout)
        self._build_summary(layout)
        self._build_buttons(layout)
        self._apply_assessment()

    # ------------------------------------------------------------- building
    def _build_header(self, layout: QVBoxLayout) -> None:
        row = QHBoxLayout()
        row.setSpacing(8)
        icon_name = "octagon-x" if self.assessment.blocked else "triangle-alert"
        color = STATE_ERROR_GRAPHIC if self.assessment.blocked else STATE_WARNING_GRAPHIC
        try:
            row.addWidget(icon_label(icon_name, size=20, color=color))
        except Exception:
            pass
        header = QLabel(f"<b>{t('settings.workspace_change.title')}</b>")
        header.setTextFormat(Qt.TextFormat.RichText)
        row.addWidget(header, 1)
        layout.addLayout(row)
        self.intro_label = _selectable(
            QLabel(
                t(
                    "settings.workspace_change.intro",
                    old=tilde_path(self.assessment.source),
                    new=tilde_path(self.assessment.target),
                )
            )
        )
        layout.addWidget(self.intro_label)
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

    def _build_buttons(self, layout: QVBoxLayout) -> None:
        row = QHBoxLayout()
        row.setSpacing(8)
        self.keep_btn = make_action_button(
            t("settings.workspace_change.keep"), kind="secondary", size="sm"
        )
        self.copy_btn = make_action_button(
            t("settings.workspace_change.copy"), kind="primary", size="sm"
        )
        self.move_btn = make_action_button(
            t("settings.workspace_change.move"), kind="secondary", size="sm"
        )
        self.cancel_btn = make_action_button(
            t("settings.workspace_change.cancel"), kind="secondary", size="sm"
        )
        self.copy_btn.setObjectName(_PRIMARY_BUTTON)
        for button in (self.keep_btn, self.move_btn, self.cancel_btn):
            button.setObjectName(_SECONDARY_BUTTON)
        self.cancel_btn.setDefault(True)
        self.keep_btn.clicked.connect(lambda _checked=False: self.choose(RelocationAction.KEEP))
        self.copy_btn.clicked.connect(lambda _checked=False: self.choose(RelocationAction.COPY))
        self.move_btn.clicked.connect(lambda _checked=False: self.choose(RelocationAction.MOVE))
        self.cancel_btn.clicked.connect(lambda _checked=False: self.reject())
        row.addWidget(self.keep_btn)
        row.addWidget(self.copy_btn)
        row.addWidget(self.move_btn)
        row.addStretch(1)
        row.addWidget(self.cancel_btn)
        layout.addLayout(row)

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

    def choose(self, action: RelocationAction) -> WorkspaceChangeOutcome:
        """Apply one of the three choices (called by buttons and tests)."""
        policy = self.selected_policy()
        if action is RelocationAction.KEEP:
            self.outcome = WorkspaceChangeOutcome(action=action, policy=policy, changed=True)
            self.accept()
            return self.outcome
        if self.assessment.blocked or not self.assessment.can_copy:
            return self.outcome
        app = QApplication.instance()
        waiting = isinstance(app, QApplication)
        if waiting:
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = run_relocation(self.assessment.source, self.assessment.target, action, policy)
        finally:
            if waiting:
                QApplication.restoreOverrideCursor()
        self.outcome = WorkspaceChangeOutcome(
            action=action, policy=policy, result=result, changed=result.ok
        )
        if result.ok:
            self.accept()
        else:
            self.show_summary(result)
        return self.outcome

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
