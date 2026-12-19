"""Workspace-change modal tests (dv-9vd4): dialog, policies, summary, wiring.

The pure relocation logic lives in curation/tests/test_workspace_relocation.py;
these tests cover the Qt dialog (three exact choices, blocked targets,
collision policy, inline failure summary, cancel) and the Settings Browse
button wiring that requires a confirmation before anything switches.
"""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import pytest
from PySide6.QtWidgets import QFileDialog

from curation.workspace import (
    DEFAULT_COLLISION_POLICY,
    CollisionPolicy,
    FileOutcome,
    FileResult,
    RelocationAction,
    RelocationResult,
)
from ui.support_bundle import tilde_path


class _FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service, username) -> None:
        self.store.pop((service, username), None)


@pytest.fixture
def pane(qapp, tmp_path, monkeypatch):
    import curation.config as cfg_module
    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(cfg_module, "_keyring", _FakeKeyring())
    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self, **_kw: None)
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    cfg = Config()
    cfg.app.workspace = tmp_path / "ws"
    cfg.app.workspace.mkdir(parents=True, exist_ok=True)
    cfg.source_path = Path(tmp_path) / "config.json"
    widget = SettingsPane(cfg)
    widget.resize(1100, 900)
    yield widget
    widget.close()
    widget.deleteLater()


def _source(tmp_path: Path) -> Path:
    src = tmp_path / "old-ws"
    (src / "downloads").mkdir(parents=True)
    (src / "downloads" / "data.csv").write_text("a,b\n", encoding="utf-8")
    return src


def _flush_deferred(qapp) -> None:
    """Run posted DeferredDelete events (see _drain_events in conftest)."""
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


# ------------------------------------------------------------------ dialog


def test_dialog_offers_three_exact_choices_plus_cancel(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    dlg = WorkspaceRelocationDialog(None, _source(tmp_path), tmp_path / "new-ws")
    assert dlg.keep_btn.text() == "Keep in old folder (switch only)"
    assert dlg.copy_btn.text() == "Copy to new folder"
    assert dlg.move_btn.text() == "Move to new folder"
    assert dlg.cancel_btn.text() == "Cancel"
    for button in (dlg.keep_btn, dlg.copy_btn, dlg.move_btn, dlg.cancel_btn):
        assert button.isEnabled()
    assert dlg.summary_label.isHidden()
    assert dlg.collision_combo.isHidden()
    assert dlg.selected_policy() is DEFAULT_COLLISION_POLICY
    dlg.deleteLater()


def test_paths_render_with_tilde_shorthand(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    target = Path.home() / "docent-workspace-change-target-not-created"
    dlg = WorkspaceRelocationDialog(None, _source(tmp_path), target)
    intro = dlg.intro_label.text()
    assert tilde_path(target) in intro
    assert "~" in intro
    assert tilde_path(tmp_path / "old-ws") in intro
    dlg.deleteLater()


def test_keep_switches_only_and_leaves_files(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    src = _source(tmp_path)
    target = tmp_path / "new-ws"
    dlg = WorkspaceRelocationDialog(None, src, target)
    outcome = dlg.choose(RelocationAction.KEEP)
    assert outcome.changed
    assert outcome.action is RelocationAction.KEEP
    assert outcome.result is None
    assert not target.exists()
    assert (src / "downloads" / "data.csv").exists()
    dlg.deleteLater()


def test_copy_choice_copies_and_verifies(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    src = _source(tmp_path)
    target = tmp_path / "new-ws"
    dlg = WorkspaceRelocationDialog(None, src, target)
    outcome = dlg.choose(RelocationAction.COPY)
    assert outcome.changed
    assert outcome.result is not None
    assert outcome.result.verified
    assert (target / "downloads" / "data.csv").read_text(encoding="utf-8") == "a,b\n"
    assert (src / "downloads" / "data.csv").exists()
    dlg.deleteLater()


def test_move_choice_moves_tree(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    src = _source(tmp_path)
    target = tmp_path / "new-ws"
    dlg = WorkspaceRelocationDialog(None, src, target)
    outcome = dlg.choose(RelocationAction.MOVE)
    assert outcome.changed
    assert outcome.result is not None
    assert outcome.result.source_removed
    assert not src.exists()
    assert (target / "downloads" / "data.csv").exists()
    dlg.deleteLater()


def test_cancel_leaves_old_workspace(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    src = _source(tmp_path)
    target = tmp_path / "new-ws"
    dlg = WorkspaceRelocationDialog(None, src, target)
    dlg.reject()
    assert not dlg.outcome.changed
    assert dlg.outcome.action is None
    assert not target.exists()
    dlg.deleteLater()


def test_blocked_target_disables_all_choices_and_shows_reasons(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    src = _source(tmp_path)
    nested = src / "inside"
    dlg = WorkspaceRelocationDialog(None, src, nested)
    assert not dlg.keep_btn.isEnabled()
    assert not dlg.copy_btn.isEnabled()
    assert not dlg.move_btn.isEnabled()
    assert dlg.cancel_btn.isEnabled()
    assert not dlg.blocked_label.isHidden()
    assert "inside the current workspace" in dlg.blocked_label.text()
    outcome = dlg.choose(RelocationAction.COPY)
    assert not outcome.changed
    assert not nested.exists()
    dlg.deleteLater()


def test_home_folder_target_is_blocked(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    dlg = WorkspaceRelocationDialog(None, _source(tmp_path), Path.home())
    assert not dlg.copy_btn.isEnabled()
    assert not dlg.move_btn.isEnabled()
    assert "home folder" in dlg.blocked_label.text()
    dlg.deleteLater()


def test_missing_source_allows_keep_only(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    dlg = WorkspaceRelocationDialog(None, tmp_path / "missing", tmp_path / "new-ws")
    assert dlg.keep_btn.isEnabled()
    assert not dlg.copy_btn.isEnabled()
    assert not dlg.move_btn.isEnabled()
    assert not dlg.copy_blocked_label.isHidden()
    dlg.deleteLater()


def test_collision_policy_default_renames_and_overwrite_replaces(qapp, tmp_path):
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    src = _source(tmp_path)
    target = tmp_path / "new-ws"
    (target / "downloads").mkdir(parents=True)
    (target / "downloads" / "data.csv").write_text("old", encoding="utf-8")

    dlg = WorkspaceRelocationDialog(None, src, target)
    assert not dlg.collision_combo.isHidden()
    assert dlg.selected_policy() is CollisionPolicy.RENAME
    outcome = dlg.choose(RelocationAction.COPY)
    assert outcome.changed
    assert (target / "downloads" / "data.csv").read_text(encoding="utf-8") == "old"
    assert (target / "downloads" / "data (2).csv").read_text(encoding="utf-8") == "a,b\n"
    dlg.deleteLater()

    overwrite_target = tmp_path / "new-ws-2"
    (overwrite_target / "downloads").mkdir(parents=True)
    (overwrite_target / "downloads" / "data.csv").write_text("old", encoding="utf-8")
    dlg2 = WorkspaceRelocationDialog(None, src, overwrite_target)
    index = dlg2.collision_combo.findData(CollisionPolicy.OVERWRITE.value)
    dlg2.collision_combo.setCurrentIndex(index)
    outcome2 = dlg2.choose(RelocationAction.COPY)
    assert outcome2.policy is CollisionPolicy.OVERWRITE
    assert (overwrite_target / "downloads" / "data.csv").read_text(encoding="utf-8") == "a,b\n"
    dlg2.deleteLater()


def test_failure_shows_inline_summary_and_does_not_switch(qapp, tmp_path, monkeypatch):
    import ui.workspace_change_dialog as module
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    src = _source(tmp_path)
    target = tmp_path / "new-ws"
    failed = RelocationResult(
        action=RelocationAction.COPY,
        source=src,
        target=target,
        policy=CollisionPolicy.RENAME,
        files=(
            FileResult(
                Path("downloads") / "data.csv",
                FileOutcome.FAILED,
                target / "downloads" / "data.csv",
                "PermissionError: access denied",
            ),
        ),
        errors=("1 file(s) failed, so the old folder was kept.",),
        excluded=(Path("state.db"),),
    )
    monkeypatch.setattr(module, "run_relocation", lambda *_a, **_k: failed)
    dlg = WorkspaceRelocationDialog(None, src, target)
    outcome = dlg.choose(RelocationAction.COPY)
    assert not outcome.changed
    assert outcome.result is failed
    assert not dlg.summary_label.isHidden()
    text = dlg.summary_label.text()
    assert "The change finished with problems" in text
    assert "0 copied, 0 renamed, 0 overwritten, 0 skipped, 1 failed." in text
    assert "downloads/data.csv" in text or "downloads\\data.csv" in text
    assert "PermissionError: access denied" in text
    assert "old folder was kept" in text
    assert dlg.cancel_btn.text() == "Close"
    assert not dlg.copy_btn.isEnabled()
    assert not dlg.move_btn.isEnabled()
    assert not dlg.keep_btn.isEnabled()
    dlg.deleteLater()


def test_summary_text_reports_fatal_and_old_removed(qapp, tmp_path):
    from ui.workspace_change_dialog import summary_text

    result = RelocationResult(
        action=RelocationAction.MOVE,
        source=tmp_path / "old",
        target=tmp_path / "new",
        policy=CollisionPolicy.RENAME,
        fatal="PermissionError: cannot create target",
        source_removed=True,
    )
    text = summary_text(result)
    assert "Could not start: PermissionError: cannot create target" in text
    assert "The old folder was removed after verification." in text


def test_wait_false_locks_choices_until_worker_lands(qapp, qtbot, tmp_path, monkeypatch):
    """Copy/Move runs on a worker (dv-zj23).

    While the transfer is in flight every choice (incl. Cancel) and the
    collision row are locked, the footer shows a running caption, and a
    failed run lands in the same inline summary as the synchronous path.
    """
    import threading

    import ui.workspace_change_dialog as module
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    src = _source(tmp_path)
    target = tmp_path / "new-ws"
    entered = threading.Event()
    release = threading.Event()

    def gated_failure(*_a, **_k):
        entered.set()
        release.wait(5.0)
        return RelocationResult(
            action=RelocationAction.COPY,
            source=src,
            target=target,
            policy=CollisionPolicy.RENAME,
            errors=("1 file(s) failed, so the old folder was kept.",),
        )

    monkeypatch.setattr(module, "run_relocation", gated_failure)
    dlg = WorkspaceRelocationDialog(None, src, target)
    outcome = dlg.choose(RelocationAction.COPY, wait=False)
    assert entered.wait(2.0), "the worker thread must have started run_relocation"
    # The transfer is still in flight: every action is locked, a running
    # caption shows, and the returned outcome is the pre-transfer one.
    for button in (dlg.keep_btn, dlg.copy_btn, dlg.move_btn, dlg.cancel_btn):
        assert not button.isEnabled(), button.text()
    assert not dlg.collision_row.isEnabled()
    assert dlg._hint is not None, "a running caption must show in the footer"
    assert not outcome.changed, "wait=False returns before the transfer lands"
    # Let the worker finish and the queued signal arrive on the GUI thread.
    release.set()
    qtbot.waitUntil(lambda: dlg._worker is None and dlg._hint is None, timeout=5000)
    assert not dlg.outcome.changed
    assert dlg.outcome.result is not None
    assert dlg.outcome.policy is CollisionPolicy.RENAME
    assert not dlg.summary_label.isHidden()
    assert "The change finished with problems" in dlg.summary_label.text()
    assert dlg.cancel_btn.text() == "Close"
    for button in (dlg.keep_btn, dlg.copy_btn, dlg.move_btn):
        assert not button.isEnabled(), button.text()
    dlg.deleteLater()


def test_cancelled_transfer_neither_switches_nor_summarizes(qapp, qtbot, tmp_path, monkeypatch):
    """A run interrupted at teardown (dv-mffl) leaves the dialog untouched.

    The worker hands ``isInterruptionRequested`` to ``run_relocation``
    (so ``stop_all_workers`` can stop a long copy/move between files),
    and a cancelled result neither accepts the dialog nor shows the
    failure summary: nothing switched and nothing failed.
    """
    import threading

    from PySide6.QtWidgets import QDialog

    import ui.workspace_change_dialog as module
    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    src = _source(tmp_path)
    target = tmp_path / "new-ws"
    entered = threading.Event()
    release = threading.Event()
    captured: dict[str, object] = {}

    def gated_cancel(*_a, **_k):
        captured.update(_k)
        entered.set()
        release.wait(5.0)
        return RelocationResult(
            action=RelocationAction.COPY,
            source=src,
            target=target,
            policy=CollisionPolicy.RENAME,
            cancelled=True,
        )

    monkeypatch.setattr(module, "run_relocation", gated_cancel)
    dlg = WorkspaceRelocationDialog(None, src, target)
    dlg.choose(RelocationAction.COPY, wait=False)
    assert entered.wait(2.0), "the worker thread must have started run_relocation"
    assert captured.get("is_cancelled") is not None, (
        "the worker must hand its interruption request to run_relocation"
    )
    release.set()
    qtbot.waitUntil(lambda: dlg._worker is None and dlg._hint is None, timeout=5000)
    assert not dlg.outcome.changed
    assert dlg.outcome.result is not None
    assert dlg.outcome.result.cancelled
    # A cancelled transfer must not present as success or as an error.
    assert dlg.result() != QDialog.DialogCode.Accepted
    assert dlg.summary_label.isHidden()
    # And the running lock was released, so the dialog is usable again.
    for button in (dlg.keep_btn, dlg.copy_btn, dlg.move_btn, dlg.cancel_btn):
        assert button.isEnabled(), button.text()
    dlg.deleteLater()


def test_dialog_cycle_leaves_no_qdialog_children(qapp, tmp_path):
    """An exec/close cycle frees the dialog (dv-kvjv).

    No QDialog instance outlives the workspace-change modal.
    """
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog
    from shiboken6 import isValid

    from ui.workspace_change_dialog import WorkspaceRelocationDialog

    dlg = WorkspaceRelocationDialog(None, _source(tmp_path), tmp_path / "new-ws")
    QTimer.singleShot(0, lambda: dlg.choose(RelocationAction.KEEP))
    dlg.exec()
    assert dlg.outcome.changed
    assert dlg._freed is True, "exec() end must schedule the free"
    _flush_deferred(qapp)
    assert not isValid(dlg), "the dialog must not survive its loop"
    leftover = [
        widget
        for widget in QApplication.allWidgets()
        if isinstance(widget, QDialog) and isValid(widget)
    ]
    assert leftover == [], f"no QDialog may outlive the cycle: {leftover}"


# ----------------------------------------------------------- settings wiring


class _FakeFileDialog:
    chosen: ClassVar[str] = ""
    calls: ClassVar[list[tuple[str, dict[str, object]]]] = []
    # The call sites read QFileDialog.Option.DontUseNativeDialog off the class
    # the module bound, so the fake must carry the same enum to resolve it.
    Option = QFileDialog.Option

    @classmethod
    def reset(cls) -> None:
        cls.calls = []

    @classmethod
    def getExistingDirectory(cls, *_args, **_kwargs):
        cls.calls.append(("getExistingDirectory", _kwargs))
        return cls.chosen

    @classmethod
    def getOpenFileName(cls, *_args, **_kwargs):
        cls.calls.append(("getOpenFileName", _kwargs))
        return (cls.chosen, "")


def test_browse_uses_themed_file_dialog_flag(pane, tmp_path, monkeypatch):
    """Ask for the themed dialog at both Settings browse call sites.

    Neither workspace browse nor tool locate may fall back to a platform-native
    dialog, or the themed sheet would not paint in either theme.
    """
    from ui.workspace_change_dialog import WorkspaceChangeOutcome

    chosen = tmp_path / "picked-ws"
    chosen.mkdir()
    _FakeFileDialog.reset()
    monkeypatch.setattr("ui.settings_dialog.QFileDialog", _FakeFileDialog)
    monkeypatch.setattr(_FakeFileDialog, "chosen", str(chosen))
    monkeypatch.setattr(
        "ui.settings_dialog.ask_workspace_change",
        lambda *_a, **_k: WorkspaceChangeOutcome(
            action=RelocationAction.KEEP,
            policy=DEFAULT_COLLISION_POLICY,
            changed=True,
        ),
    )
    pane._browse_workspace()
    assert _FakeFileDialog.calls, "the folder browse must hit the file dialog"
    _name, kwargs = _FakeFileDialog.calls[-1]
    assert kwargs.get("options") == _FakeFileDialog.Option.DontUseNativeDialog, (
        "workspace browse must opt out of the native dialog"
    )
    pane._browse_tool("exiftool")
    assert _FakeFileDialog.calls[-1][0] == "getOpenFileName"
    assert _FakeFileDialog.calls[-1][1]["options"] == _FakeFileDialog.Option.DontUseNativeDialog, (
        "tool locate must opt out of the native dialog"
    )


def test_browse_shows_confirmation_and_switches_on_keep(pane, tmp_path, monkeypatch):
    import ui.workspace_change_dialog as modal

    chosen = tmp_path / "picked-ws"
    chosen.mkdir()
    seen: list[tuple[Path, Path]] = []

    class _Modal:
        def __init__(self, _parent, source, target) -> None:
            seen.append((Path(source), Path(target)))
            self.outcome = modal.WorkspaceChangeOutcome(
                action=RelocationAction.KEEP,
                policy=DEFAULT_COLLISION_POLICY,
                changed=True,
            )

        def exec(self) -> int:
            return 1

    monkeypatch.setattr("ui.settings_dialog.QFileDialog", _FakeFileDialog)
    monkeypatch.setattr(_FakeFileDialog, "chosen", str(chosen))
    monkeypatch.setattr(modal, "WorkspaceRelocationDialog", _Modal)
    pane._browse_workspace()
    assert seen == [(Path(pane._config.app.workspace), chosen)]
    assert pane.workspace_edit.text() == str(chosen)


def test_browse_cancel_leaves_workspace_text_unchanged(pane, tmp_path, monkeypatch):
    import ui.workspace_change_dialog as modal

    old_text = pane.workspace_edit.text()
    chosen = tmp_path / "picked-ws"
    chosen.mkdir()

    class _Modal:
        def __init__(self, _parent, _source, _target) -> None:
            self.outcome = modal.WorkspaceChangeOutcome(
                action=None, policy=DEFAULT_COLLISION_POLICY, changed=False
            )

        def exec(self) -> int:
            return 0

    monkeypatch.setattr("ui.settings_dialog.QFileDialog", _FakeFileDialog)
    monkeypatch.setattr(_FakeFileDialog, "chosen", str(chosen))
    monkeypatch.setattr(modal, "WorkspaceRelocationDialog", _Modal)
    pane._browse_workspace()
    assert pane.workspace_edit.text() == old_text


def test_browse_same_folder_skips_confirmation(pane, monkeypatch):
    class _NoModal:
        def __init__(self, *_args, **_kwargs) -> None:
            raise AssertionError("modal must not open for the current folder")

    monkeypatch.setattr("ui.settings_dialog.QFileDialog", _FakeFileDialog)
    monkeypatch.setattr(_FakeFileDialog, "chosen", pane.workspace_edit.text())
    monkeypatch.setattr("ui.settings_dialog.ask_workspace_change", _NoModal)
    pane._browse_workspace()
    assert pane.workspace_edit.text() == _FakeFileDialog.chosen


def test_browse_calls_ask_with_config_workspace(pane, tmp_path, monkeypatch):
    chosen = tmp_path / "picked-ws"
    chosen.mkdir()
    calls: list[tuple[Path, Path]] = []

    def fake_ask(_parent, source, target):
        calls.append((Path(source), Path(target)))
        return WorkspaceChangeOutcome(
            action=RelocationAction.KEEP,
            policy=DEFAULT_COLLISION_POLICY,
            changed=True,
        )

    from ui.workspace_change_dialog import WorkspaceChangeOutcome

    monkeypatch.setattr("ui.settings_dialog.QFileDialog", _FakeFileDialog)
    monkeypatch.setattr(_FakeFileDialog, "chosen", str(chosen))
    monkeypatch.setattr("ui.settings_dialog.ask_workspace_change", fake_ask)
    pane._browse_workspace()
    assert calls == [(Path(pane._config.app.workspace), chosen)]
    assert pane.workspace_edit.text() == str(chosen)
