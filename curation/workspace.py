"""Workspace relocation: assess a target folder, plan a copy/move, execute it.

Pure filesystem logic with no Qt and no view imports, so the Settings
workspace-change flow can be unit-tested headless.  The flow is split:

- ``assess_target(source, target)`` classifies the destination before
  anything is touched: hard reasons (system folders, the home folder
  itself, nesting loops, an unwritable or non-folder target) block the
  switch, softer warnings are shown but allowed.
- ``plan_relocation(source, target, action, policy)`` enumerates the
  current workspace first and decides per file what will happen: copy,
  overwrite, rename (keep both), or skip.
- ``execute_plan(plan)`` carries out the plan with ``shutil.copy2``
  (mtimes preserved), collecting per-file errors instead of raising.
  For a move the old tree is removed only after every copied file has
  been verified at the destination; a failed or skipped file keeps the
  old folder intact.

The live SQLite state files (``state.db`` and its journal companions) at
the workspace root are never copied: a running app may hold them open, so
a copied database could be torn.  The plan records them as ``excluded``
so the interface can say so before the curator confirms.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

#: Live database files at the workspace root; never copied (see module doc).
STATE_FILE_NAMES: tuple[str, ...] = (
    "state.db",
    "state.db-wal",
    "state.db-shm",
    "state.db-journal",
)


class RelocationAction(Enum):
    """What to do with the old workspace when switching to a new folder."""

    KEEP = "keep"
    COPY = "copy"
    MOVE = "move"


class CollisionPolicy(Enum):
    """Per-file rule when a file with the same relative path exists at the target."""

    SKIP = "skip"
    RENAME = "rename"
    OVERWRITE = "overwrite"


#: Defined default: never destroy a file or lose one to a name clash.
DEFAULT_COLLISION_POLICY = CollisionPolicy.RENAME


class FileOutcome(Enum):
    """Planned (before execute) or final (after execute) state of one file."""

    COPIED = "copied"
    RENAMED = "renamed"
    OVERWRITTEN = "overwritten"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass(frozen=True)
class TargetAssessment:
    """Result of checking a candidate workspace folder before touching it."""

    source: Path
    target: Path
    #: Hard blockers: the switch itself is refused (system folder, nesting, ...).
    reasons: tuple[str, ...] = ()
    #: Blockers that apply only to Copy/Move (e.g. current workspace missing).
    copy_blockers: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    existing_files: int = 0
    collisions: int = 0

    @property
    def blocked(self) -> bool:
        return bool(self.reasons)

    @property
    def can_copy(self) -> bool:
        return not self.reasons and not self.copy_blockers


@dataclass(frozen=True)
class PlannedFile:
    """One source file and what the plan will do with it at the target."""

    relative: Path
    size: int
    outcome: FileOutcome
    destination_name: str


@dataclass(frozen=True)
class RelocationPlan:
    """Enumerated work: files with their planned outcome, plus empty dirs."""

    source: Path
    target: Path
    action: RelocationAction
    policy: CollisionPolicy
    files: tuple[PlannedFile, ...] = ()
    directories: tuple[Path, ...] = ()
    excluded: tuple[Path, ...] = ()
    copy_bytes: int = 0

    @property
    def collisions(self) -> int:
        return sum(1 for f in self.files if f.outcome is not FileOutcome.COPIED)


@dataclass(frozen=True)
class FileResult:
    """Final state of one planned file after execution."""

    relative: Path
    outcome: FileOutcome
    destination: Path
    error: str = ""


@dataclass(frozen=True)
class RelocationResult:
    """Outcome of a copy/move run; never raised, always summarised."""

    action: RelocationAction
    source: Path
    target: Path
    policy: CollisionPolicy
    files: tuple[FileResult, ...] = ()
    excluded: tuple[Path, ...] = ()
    errors: tuple[str, ...] = ()
    verified: bool = False
    source_removed: bool = False
    fatal: str = ""
    #: True when the run was stopped partway (the caller asked for
    #: cancellation). Nothing destructive follows a cancellation: a move
    #: keeps the old folder and only the files already copied land in
    #: ``files``.
    cancelled: bool = False

    def _count(self, outcome: FileOutcome) -> int:
        return sum(1 for item in self.files if item.outcome is outcome)

    @property
    def copied(self) -> int:
        return self._count(FileOutcome.COPIED)

    @property
    def renamed(self) -> int:
        return self._count(FileOutcome.RENAMED)

    @property
    def overwritten(self) -> int:
        return self._count(FileOutcome.OVERWRITTEN)

    @property
    def skipped(self) -> int:
        return self._count(FileOutcome.SKIPPED)

    @property
    def failed(self) -> int:
        return self._count(FileOutcome.FAILED)

    @property
    def failures(self) -> tuple[FileResult, ...]:
        return tuple(item for item in self.files if item.outcome is FileOutcome.FAILED)

    @property
    def has_failures(self) -> bool:
        return bool(self.fatal) or bool(self.errors) or self.failed > 0

    @property
    def ok(self) -> bool:
        # A cancelled run did not complete: never reports ok, so a caller
        # cannot treat a stopped transfer as a switched workspace.
        return not self.cancelled and not self.has_failures


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path.absolute()


def _system_reasons(target: Path) -> list[str]:
    """Block drive roots, the home folder itself and OS-owned folders."""
    reasons: list[str] = []
    home = _resolved(Path.home())
    if target == target.parent:
        reasons.append(f"{target} is a drive root, not a workspace folder.")
        return reasons
    if target == home:
        reasons.append(f"{target} is the home folder itself; choose a folder inside it.")
    for root, label in _system_roots(home):
        root_resolved = _resolved(root)
        if target == root_resolved or target.is_relative_to(root_resolved):
            reasons.append(f"{target} is inside a {label} ({root_resolved}).")
            break
    return reasons


def _system_roots(home: Path) -> list[tuple[Path, str]]:
    if os.name == "nt":
        env = os.environ
        win = env.get("WINDIR") or env.get("SystemRoot") or r"C:\Windows"
        roots: list[tuple[Path, str]] = [(Path(win), "Windows system folder")]
        for key in ("ProgramFiles", "ProgramFiles(x86)", "ProgramData"):
            value = env.get(key)
            if value:
                roots.append((Path(value), "system programs folder"))
        return roots
    names = (
        ("/usr", "system folder"),
        ("/etc", "system folder"),
        ("/bin", "system folder"),
        ("/sbin", "system folder"),
        ("/lib", "system folder"),
        ("/lib64", "system folder"),
        ("/boot", "system folder"),
        ("/dev", "system folder"),
        ("/proc", "system folder"),
        ("/sys", "system folder"),
        ("/System", "macOS system folder"),
        ("/Library", "macOS system folder"),
        ("/Applications", "macOS applications folder"),
        ("/private", "system folder"),
    )
    return [(Path(p), label) for p, label in names]


def _writable_problem(target: Path) -> str:
    probe = target
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    if not probe.exists():
        return f"The drive or folder for {target} does not exist."
    if not probe.is_dir():
        return f"{probe} is not a folder."
    if not os.access(probe, os.W_OK | os.X_OK):
        return f"{probe} is not writable."
    if target.exists() and not os.access(target, os.W_OK | os.X_OK):
        return f"{target} is not writable."
    return ""


def _different_drive(source: Path, target: Path) -> bool:
    if os.name != "nt":
        try:
            return os.stat(source).st_dev != os.stat(target).st_dev
        except OSError:
            return False
    src_drive, _ = os.path.splitdrive(str(_resolved(source)))
    dst_drive, _ = os.path.splitdrive(str(_resolved(target)))
    return bool(src_drive and dst_drive and src_drive.lower() != dst_drive.lower())


def _enumerate(root: Path) -> tuple[list[Path], list[Path]]:
    """Return (file relative paths, directory relative paths), sorted."""
    files: list[Path] = []
    dirs: list[Path] = []
    if not root.is_dir():
        return files, dirs
    for current, dirnames, filenames in os.walk(root, followlinks=False):
        cur = Path(current)
        rel = cur.relative_to(root)
        real_dirs: list[str] = []
        for name in sorted(dirnames):
            if (cur / name).is_symlink():
                # A symlinked folder is treated as a file entry so it fails
                # loudly instead of becoming an empty folder.
                filenames.append(name)
            else:
                real_dirs.append(name)
        dirnames[:] = real_dirs
        if rel != Path("."):
            dirs.append(rel)
        for name in sorted(filenames):
            files.append(rel / name)
    return files, dirs


def _is_excluded_state(relative: Path) -> bool:
    return len(relative.parts) == 1 and relative.parts[0] in STATE_FILE_NAMES


def _relation_reasons(src: Path, tgt: Path) -> list[str]:
    if tgt == src:
        return ["The new folder is the current workspace folder."]
    if tgt.is_relative_to(src):
        return ["The new folder is inside the current workspace folder."]
    if src.is_relative_to(tgt):
        return ["The current workspace folder is inside the new folder."]
    return []


def _target_reasons(src: Path, tgt: Path) -> list[str]:
    reasons = _relation_reasons(src, tgt)
    for system_reason in _system_reasons(tgt):
        if system_reason not in reasons:
            reasons.append(system_reason)
    if tgt.exists() and not tgt.is_dir():
        reasons.append(f"{tgt} is a file, not a folder.")
    if not reasons:
        problem = _writable_problem(tgt)
        if problem:
            reasons.append(problem)
    return reasons


def _existing_file_count(root: Path) -> int:
    if not root.is_dir():
        return 0
    return sum(1 for _cur, _dirs, names in os.walk(root) for _name in names)


def assess_target(source: Path, target: Path) -> TargetAssessment:
    """Classify ``target`` as a workspace location without touching disk."""
    src = _resolved(Path(source))
    tgt = _resolved(Path(target))
    reasons = _target_reasons(src, tgt)
    copy_blockers: list[str] = []
    warnings: list[str] = []

    if not src.exists():
        copy_blockers.append(
            "The current workspace folder does not exist, so there is nothing to copy or move."
        )
    elif not src.is_dir():
        copy_blockers.append(
            "The current workspace path is not a folder, so there is nothing to copy or move."
        )

    existing_files = 0
    collisions = 0
    if not reasons and not copy_blockers:
        source_files, _ = _enumerate(src)
        source_files = [f for f in source_files if not _is_excluded_state(f)]
        existing_files = _existing_file_count(tgt)
        collisions = sum(1 for rel in source_files if (tgt / rel).exists())
        if not source_files:
            warnings.append("The current workspace folder has no files to copy.")
        if existing_files:
            warnings.append(
                f"The new folder already has {existing_files} file(s); "
                f"{collisions} name(s) collide with the current workspace."
            )
        if source_files and _different_drive(src, tgt):
            warnings.append(
                "The new folder is on a different drive; Move copies every file, "
                "verifies it, then removes the old folder."
            )
    return TargetAssessment(
        source=src,
        target=tgt,
        reasons=tuple(reasons),
        copy_blockers=tuple(copy_blockers),
        warnings=tuple(warnings),
        existing_files=existing_files,
        collisions=collisions,
    )


def _rename_candidate(dest_dir: Path, name: str, taken: set[str]) -> str:
    base = Path(name)
    stem = base.stem or name
    suffix = base.suffix
    index = 2
    while True:
        candidate = f"{stem} ({index}){suffix}"
        key = candidate.lower() if os.name == "nt" else candidate
        if key not in taken and not (dest_dir / candidate).exists():
            return candidate
        index += 1


def plan_relocation(
    source: Path,
    target: Path,
    action: RelocationAction = RelocationAction.COPY,
    policy: CollisionPolicy = DEFAULT_COLLISION_POLICY,
) -> RelocationPlan:
    """Enumerate the workspace and decide each file's destination outcome."""
    src = Path(source)
    tgt = Path(target)
    files, dirs = _enumerate(src)
    planned: list[PlannedFile] = []
    excluded: list[Path] = []
    reserved: dict[Path, set[str]] = {}
    copy_bytes = 0
    for relative in files:
        if _is_excluded_state(relative):
            excluded.append(relative)
            continue
        src_file = src / relative
        try:
            size = src_file.stat().st_size
        except OSError:
            size = 0
        name = relative.name
        dest_relative = tgt / relative
        outcome = FileOutcome.COPIED
        if dest_relative.exists():
            if policy is CollisionPolicy.SKIP:
                outcome = FileOutcome.SKIPPED
            elif policy is CollisionPolicy.OVERWRITE:
                outcome = FileOutcome.OVERWRITTEN
                copy_bytes += size
            else:
                outcome = FileOutcome.RENAMED
                taken = reserved.setdefault(relative.parent, set())
                name = _rename_candidate(dest_relative.parent, name, taken)
                taken.add(name.lower() if os.name == "nt" else name)
                copy_bytes += size
        else:
            copy_bytes += size
        planned.append(PlannedFile(relative, size, outcome, name))
    return RelocationPlan(
        source=src,
        target=tgt,
        action=action,
        policy=policy,
        files=tuple(planned),
        directories=tuple(dirs),
        excluded=tuple(excluded),
        copy_bytes=copy_bytes,
    )


def _verify_destination(plan: RelocationPlan, results: list[FileResult]) -> tuple[bool, list[str]]:
    """Every planned, non-skipped, non-failed file exists at target with its size."""
    problems: list[str] = []
    for item in results:
        if item.outcome in (FileOutcome.SKIPPED, FileOutcome.FAILED):
            continue
        try:
            expected = (plan.source / item.relative).stat().st_size
            actual = item.destination.stat().st_size
        except OSError as exc:
            problems.append(f"{item.relative}: could not verify at destination ({exc})")
            continue
        if expected != actual:
            problems.append(
                f"{item.relative}: size differs at destination ({actual} bytes, expected {expected})"
            )
    return not problems, problems


def _copy_one(plan: RelocationPlan, item: PlannedFile, dest: Path) -> FileResult:
    src_file = plan.source / item.relative
    if item.outcome is FileOutcome.SKIPPED:
        return FileResult(item.relative, FileOutcome.SKIPPED, dest)
    try:
        if src_file.is_symlink():
            raise OSError("symbolic links are not copied")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_file, dest)
    except Exception as exc:
        return FileResult(item.relative, FileOutcome.FAILED, dest, f"{type(exc).__name__}: {exc}")
    return FileResult(item.relative, item.outcome, dest)


def execute_plan(
    plan: RelocationPlan, *, is_cancelled: Callable[[], bool] | None = None
) -> RelocationResult:
    """Carry out ``plan``; per-file errors are collected, never raised.

    ``is_cancelled`` is polled between files (and before the destination
    is touched); once truthy the run stops copying, marks the result
    ``cancelled`` and never removes the source.
    """
    result = RelocationResult(
        action=plan.action,
        source=plan.source,
        target=plan.target,
        policy=plan.policy,
        excluded=plan.excluded,
    )
    try:
        return _execute_inner(plan, result, is_cancelled)
    except Exception as exc:
        return RelocationResult(
            action=result.action,
            source=result.source,
            target=result.target,
            policy=result.policy,
            excluded=result.excluded,
            fatal=f"{type(exc).__name__}: {exc}",
        )


def _cancelled(is_cancelled: Callable[[], bool] | None) -> bool:
    """Return True when the caller asked to stop and cancellation was signalled."""
    return is_cancelled is not None and is_cancelled()


def _copy_files(
    plan: RelocationPlan, is_cancelled: Callable[[], bool] | None
) -> tuple[list[FileResult], bool]:
    """Copy every planned file; return ``(results, cancelled)``.

    Stops at the next planned file once ``is_cancelled`` turns truthy, so
    a quitting app can cut a long transfer short (dv-mffl).
    """
    results: list[FileResult] = []
    for item in plan.files:
        if _cancelled(is_cancelled):
            return results, True
        dest_dir = plan.target / item.relative.parent
        results.append(_copy_one(plan, item, dest_dir / item.destination_name))
    return results, False


def _execute_inner(
    plan: RelocationPlan,
    result: RelocationResult,
    is_cancelled: Callable[[], bool] | None,
) -> RelocationResult:
    errors: list[str] = []
    try:
        plan.target.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return RelocationResult(
            action=plan.action,
            source=plan.source,
            target=plan.target,
            policy=plan.policy,
            excluded=plan.excluded,
            fatal=f"could not create the new folder: {type(exc).__name__}: {exc}",
        )
    for rel_dir in plan.directories:
        try:
            (plan.target / rel_dir).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            errors.append(f"{rel_dir}: could not create folder ({exc})")
    results, cancelled = _copy_files(plan, is_cancelled)
    if cancelled:
        # Stopped mid-run (app teardown): report the files copied so
        # far and never reach the move/removal step below.
        return RelocationResult(
            action=plan.action,
            source=plan.source,
            target=plan.target,
            policy=plan.policy,
            files=tuple(results),
            excluded=plan.excluded,
            cancelled=True,
        )
    # Preserve folder mtimes best-effort (files already carry theirs via copy2).
    for rel_dir in plan.directories:
        try:
            shutil.copystat(plan.source / rel_dir, plan.target / rel_dir)
        except OSError:
            pass
    verified, verify_problems = _verify_destination(plan, results)
    errors.extend(verify_problems)
    failed = sum(1 for item in results if item.outcome is FileOutcome.FAILED)
    skipped = sum(1 for item in results if item.outcome is FileOutcome.SKIPPED)
    source_removed = False
    if plan.action is RelocationAction.MOVE:
        if skipped:
            errors.append(
                f"{skipped} file(s) were skipped at the destination, so the old folder was kept."
            )
        if failed:
            errors.append(f"{failed} file(s) failed, so the old folder was kept.")
        if verified and not errors and not failed and not skipped:
            try:
                shutil.rmtree(plan.source)
                source_removed = True
            except OSError as exc:
                errors.append(f"the old folder could not be removed: {exc}")
    return RelocationResult(
        action=plan.action,
        source=plan.source,
        target=plan.target,
        policy=plan.policy,
        files=tuple(results),
        excluded=plan.excluded,
        errors=tuple(errors),
        verified=verified,
        source_removed=source_removed,
    )


def run_relocation(
    source: Path,
    target: Path,
    action: RelocationAction,
    policy: CollisionPolicy = DEFAULT_COLLISION_POLICY,
    *,
    is_cancelled: Callable[[], bool] | None = None,
) -> RelocationResult:
    """Plan then execute; any unexpected error lands in the returned summary.

    ``is_cancelled`` is passed through to :func:`execute_plan` so a worker
    can stop a long copy/move at teardown (see :class:`RelocationResult.cancelled`).
    """
    try:
        plan = plan_relocation(source, target, action, policy)
    except Exception as exc:
        return RelocationResult(
            action=action,
            source=Path(source),
            target=Path(target),
            policy=policy,
            fatal=f"{type(exc).__name__}: {exc}",
        )
    return execute_plan(plan, is_cancelled=is_cancelled)
