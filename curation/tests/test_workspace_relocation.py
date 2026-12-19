"""Workspace relocation tests (dv-9vd4): assessment, planning, execution.

Pure filesystem tests (tmp_path, no Qt): system-folder and nesting
blocks, collision policies, mtime preservation, excluded live state
files, per-file error collection, and the rule that a move never
removes the old workspace until every file is verified at the target.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

import curation.workspace as ws
from curation.workspace import (
    DEFAULT_COLLISION_POLICY,
    CollisionPolicy,
    FileOutcome,
    RelocationAction,
    assess_target,
    execute_plan,
    plan_relocation,
    run_relocation,
)


def _workspace(root: Path) -> Path:
    src = root / "old-ws"
    (src / "downloads" / "doi_1").mkdir(parents=True)
    (src / "downloads" / "doi_1" / "data.csv").write_bytes(b"a,b\n1,2\n")
    (src / "empty-dir").mkdir()
    (src / "caches").mkdir()
    (src / "caches" / "index.json").write_bytes(b"{}")
    (src / "state.db").write_bytes(b"sqlite-live")
    return src


# ------------------------------------------------------------- assessment


def test_default_collision_policy_is_rename():
    assert DEFAULT_COLLISION_POLICY is CollisionPolicy.RENAME


def test_same_folder_is_blocked(tmp_path):
    src = _workspace(tmp_path)
    assessment = assess_target(src, src)
    assert assessment.blocked
    assert any("current workspace" in reason for reason in assessment.reasons)
    assert not assessment.can_copy


def test_nested_target_blocks(tmp_path):
    src = _workspace(tmp_path)
    assessment = assess_target(src, src / "inside")
    assert assessment.blocked
    assert any("inside the current workspace" in reason for reason in assessment.reasons)


def test_target_containing_current_workspace_blocks(tmp_path):
    src = _workspace(tmp_path)
    assessment = assess_target(src, src.parent)
    assert assessment.blocked
    assert any("inside the new folder" in reason for reason in assessment.reasons)


def test_drive_root_and_home_are_blocked(tmp_path):
    src = _workspace(tmp_path)
    root = Path(Path.home().anchor)
    assert assess_target(src, root).blocked
    home_assessment = assess_target(src, Path.home())
    assert home_assessment.blocked
    assert any("home folder" in reason for reason in home_assessment.reasons)


def test_target_that_is_a_file_is_blocked(tmp_path):
    src = _workspace(tmp_path)
    a_file = tmp_path / "not-a-folder.txt"
    a_file.write_text("x", encoding="utf-8")
    assessment = assess_target(src, a_file)
    assert assessment.blocked
    assert any("is a file" in reason for reason in assessment.reasons)


def test_unwritable_target_is_blocked(tmp_path, monkeypatch):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    monkeypatch.setattr(os, "access", lambda *_args, **_kwargs: False)
    assessment = assess_target(src, target)
    assert assessment.blocked
    assert any("not writable" in reason for reason in assessment.reasons)


def test_missing_source_blocks_copy_but_not_keep(tmp_path):
    assessment = assess_target(tmp_path / "missing", tmp_path / "new-ws")
    assert not assessment.blocked
    assert not assessment.can_copy
    assert any("does not exist" in reason for reason in assessment.copy_blockers)


def test_existing_target_warns_with_counts(tmp_path):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    (target / "downloads" / "doi_1").mkdir(parents=True)
    (target / "downloads" / "doi_1" / "data.csv").write_text("other", encoding="utf-8")
    (target / "unrelated.txt").write_text("x", encoding="utf-8")
    assessment = assess_target(src, target)
    assert assessment.can_copy
    assert assessment.existing_files == 2
    assert assessment.collisions == 1
    assert any("already has 2 file(s)" in warning for warning in assessment.warnings)


def test_empty_source_warns(tmp_path):
    src = tmp_path / "empty-ws"
    src.mkdir()
    assessment = assess_target(src, tmp_path / "new-ws")
    assert assessment.can_copy
    assert any("no files" in warning for warning in assessment.warnings)


# --------------------------------------------------------------- planning


def test_plan_enumerates_and_excludes_live_state(tmp_path):
    src = _workspace(tmp_path)
    plan = plan_relocation(src, tmp_path / "new-ws", RelocationAction.COPY)
    relatives = {item.relative.as_posix() for item in plan.files}
    assert relatives == {"downloads/doi_1/data.csv", "caches/index.json"}
    assert plan.excluded == (Path("state.db"),)
    assert Path("empty-dir") in plan.directories
    assert all(item.outcome is FileOutcome.COPIED for item in plan.files)
    assert plan.copy_bytes == len("a,b\n1,2\n") + len("{}")


def test_plan_rename_keeps_both(tmp_path):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    (target / "caches").mkdir(parents=True)
    (target / "caches" / "index.json").write_text("old", encoding="utf-8")
    plan = plan_relocation(src, target, RelocationAction.COPY, CollisionPolicy.RENAME)
    renamed = [item for item in plan.files if item.relative.name == "index.json"]
    assert renamed
    assert renamed[0].outcome is FileOutcome.RENAMED
    assert renamed[0].destination_name == "index (2).json"


def test_plan_skip_and_overwrite(tmp_path):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    (target / "caches").mkdir(parents=True)
    (target / "caches" / "index.json").write_text("old", encoding="utf-8")
    skip_plan = plan_relocation(src, target, RelocationAction.COPY, CollisionPolicy.SKIP)
    skipped = [item for item in skip_plan.files if item.relative.name == "index.json"]
    assert skipped[0].outcome is FileOutcome.SKIPPED
    assert skip_plan.copy_bytes == len("a,b\n1,2\n")
    overwrite_plan = plan_relocation(src, target, RelocationAction.COPY, CollisionPolicy.OVERWRITE)
    overwritten = [item for item in overwrite_plan.files if item.relative.name == "index.json"]
    assert overwritten[0].outcome is FileOutcome.OVERWRITTEN


# ------------------------------------------------------------- execution


def test_copy_preserves_mtimes_and_leaves_source(tmp_path):
    src = _workspace(tmp_path)
    old_mtime = 1_600_000_000
    os.utime(src / "caches" / "index.json", (old_mtime, old_mtime))
    target = tmp_path / "new-ws"
    result = run_relocation(src, target, RelocationAction.COPY)
    assert result.ok
    assert result.verified
    assert result.copied == 2
    assert not result.source_removed
    assert (target / "downloads" / "doi_1" / "data.csv").read_text(encoding="utf-8") == "a,b\n1,2\n"
    assert (target / "empty-dir").is_dir()
    assert int((target / "caches" / "index.json").stat().st_mtime) == old_mtime
    assert not (target / "state.db").exists()
    assert result.excluded == (Path("state.db"),)
    assert (src / "downloads" / "doi_1" / "data.csv").exists()
    assert (src / "state.db").exists()


def test_copy_rename_policy_writes_second_file(tmp_path):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    (target / "caches").mkdir(parents=True)
    (target / "caches" / "index.json").write_text("old", encoding="utf-8")
    result = run_relocation(src, target, RelocationAction.COPY, CollisionPolicy.RENAME)
    assert result.ok
    assert result.renamed == 1
    assert (target / "caches" / "index.json").read_text(encoding="utf-8") == "old"
    assert (target / "caches" / "index (2).json").read_text(encoding="utf-8") == "{}"


def test_copy_skip_leaves_existing_file(tmp_path):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    (target / "caches").mkdir(parents=True)
    (target / "caches" / "index.json").write_text("old", encoding="utf-8")
    result = run_relocation(src, target, RelocationAction.COPY, CollisionPolicy.SKIP)
    assert result.ok
    assert result.skipped == 1
    assert (target / "caches" / "index.json").read_text(encoding="utf-8") == "old"


def test_copy_overwrite_policy_replaces_file(tmp_path):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    (target / "caches").mkdir(parents=True)
    (target / "caches" / "index.json").write_text("old", encoding="utf-8")
    result = run_relocation(src, target, RelocationAction.COPY, CollisionPolicy.OVERWRITE)
    assert result.ok
    assert result.overwritten == 1
    assert (target / "caches" / "index.json").read_text(encoding="utf-8") == "{}"


def test_copy_collects_per_file_errors_without_raising(tmp_path, monkeypatch):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    real_copy = shutil.copy2

    def flaky_copy(a, b, *args, **kwargs):
        if str(a).endswith("data.csv"):
            raise PermissionError("access denied")
        return real_copy(a, b, *args, **kwargs)

    monkeypatch.setattr(shutil, "copy2", flaky_copy)
    result = run_relocation(src, target, RelocationAction.COPY)
    assert not result.ok
    assert result.failed == 1
    assert result.copied == 1
    failures = result.failures
    assert failures[0].relative == Path("downloads/doi_1/data.csv")
    assert "PermissionError: access denied" in failures[0].error
    assert (src / "downloads" / "doi_1" / "data.csv").exists()


def test_move_removes_old_tree_after_verification(tmp_path):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    result = run_relocation(src, target, RelocationAction.MOVE)
    assert result.ok
    assert result.verified
    assert result.source_removed
    assert not src.exists()
    assert (target / "caches" / "index.json").read_text(encoding="utf-8") == "{}"


def test_move_keeps_old_tree_when_a_file_fails(tmp_path, monkeypatch):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"

    def failing_copy(a, b, *args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copy2", failing_copy)
    result = run_relocation(src, target, RelocationAction.MOVE)
    assert not result.ok
    assert not result.source_removed
    assert src.exists()
    assert any("old folder was kept" in error for error in result.errors)


def test_move_keeps_old_tree_when_files_are_skipped(tmp_path):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    (target / "caches").mkdir(parents=True)
    (target / "caches" / "index.json").write_text("old", encoding="utf-8")
    result = run_relocation(src, target, RelocationAction.MOVE, CollisionPolicy.SKIP)
    assert not result.source_removed
    assert src.exists()
    assert any("skipped" in error for error in result.errors)


def test_move_keeps_old_tree_when_verification_fails(tmp_path, monkeypatch):
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"

    def truncated_copy(a, b, *args, **kwargs):
        Path(b).parent.mkdir(parents=True, exist_ok=True)
        Path(b).write_bytes(b"x")

    monkeypatch.setattr(shutil, "copy2", truncated_copy)
    result = run_relocation(src, target, RelocationAction.MOVE)
    assert not result.verified
    assert not result.source_removed
    assert src.exists()
    assert any("size differs" in error for error in result.errors)


# ------------------------------------------------------ cancellation (dv-mffl)


def test_cancelled_run_stops_between_files_and_reports_cancelled(tmp_path):
    """A copy cancelled partway stops, keeps the source, marks cancelled."""
    src = _workspace(tmp_path)
    target = tmp_path / "new-ws"
    calls = {"n": 0}

    def cancel_after_first():
        calls["n"] += 1
        return calls["n"] > 1

    result = run_relocation(src, target, RelocationAction.COPY, is_cancelled=cancel_after_first)
    assert result.cancelled
    assert not result.ok
    assert result.copied == 1  # the first file landed; the second poll stopped the run
    assert src.exists()  # copy never touches the source anyway
    assert target.is_dir()


def test_cancelled_before_any_file_copies_nothing(tmp_path):
    src = _workspace(tmp_path)
    result = run_relocation(
        src, tmp_path / "new-ws", RelocationAction.COPY, is_cancelled=lambda: True
    )
    assert result.cancelled
    assert not result.ok
    assert result.copied == 0
    assert src.exists()


def test_cancelled_move_never_removes_old_workspace(tmp_path):
    src = _workspace(tmp_path)
    result = run_relocation(
        src, tmp_path / "new-ws", RelocationAction.MOVE, is_cancelled=lambda: True
    )
    assert result.cancelled
    assert not result.ok
    assert not result.source_removed
    assert src.exists()


def test_execute_plan_reports_fatal_when_target_is_a_file(tmp_path):
    src = _workspace(tmp_path)
    target = tmp_path / "blocked"
    target.write_text("not a folder", encoding="utf-8")
    plan = plan_relocation(src, target, RelocationAction.COPY)
    result = execute_plan(plan)
    assert result.fatal
    assert not result.ok
    assert src.exists()


def test_run_relocation_never_raises_on_unexpected_plan_error(tmp_path, monkeypatch):
    def explode(*_args, **_kwargs):
        raise RuntimeError("walk exploded")

    monkeypatch.setattr(ws, "_enumerate", explode)
    result = run_relocation(tmp_path / "src", tmp_path / "dst", RelocationAction.COPY)
    assert result.fatal
    assert "RuntimeError: walk exploded" in result.fatal


def test_symlinks_fail_loudly(tmp_path):
    src = tmp_path / "old-ws"
    src.mkdir()
    (src / "real.txt").write_text("x", encoding="utf-8")
    try:
        (src / "link.txt").symlink_to(src / "real.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    result = run_relocation(src, tmp_path / "new-ws", RelocationAction.COPY)
    assert result.failed == 1
    assert any("symbolic link" in item.error for item in result.failures)
    assert result.copied == 1


def test_missing_source_plan_copies_nothing(tmp_path):
    result = run_relocation(tmp_path / "missing", tmp_path / "new-ws", RelocationAction.COPY)
    assert result.ok
    assert result.copied == 0
    assert (tmp_path / "new-ws").is_dir()
