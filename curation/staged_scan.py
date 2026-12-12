"""One walk of a staged dataset tree, shared by every caller (dv-t5b7 part B).

Opening or refreshing a dataset asks the same questions of the staged
directory from three places:

* the Dataset-checks card - which files will the checks run on
  (``ui/dataset/header_section.py``),
* the File Manifest - which inventory paths are on disk, and the staged
  listing itself when no inventory was ever loaded
  (``ui/dataset/files_section.py``),
* the content rules - how many files, how many bytes, the newest mtime,
  a per-file fingerprint, and the files themselves (``curation/review_rules.py``).

Each of them used to walk the tree on its own, so one open walked the same
directory three to five times. :func:`scan_staged_tree` walks once and
remembers the result per root: the refresh that changed the tree asks with
``refresh=True``, and every other caller in that refresh reads the same
scan without touching the disk again.

Qt-free on purpose: the core may not import the view, and the view is one
of the callers.

Security/robustness notes (dv-75ux):

* Symlinked files are skipped, exactly as ``engine.runner.collect_files``
  skips them — a staged symlink could point outside the staged root, and
  the manifest/content rules must never read through it.
* A walk that fails with ``OSError`` is NOT an empty scan: the result
  carries ``error`` (exception type only, never a path) and no files, so
  callers surface it as unknown/incomplete instead of "nothing staged".
* Fingerprint limitation: the per-file fingerprint is size + mtime +
  ctime + a head/tail content sample. On Windows ``st_ctime_ns`` is the
  file's creation time, not a change time, so a same-size in-place
  rewrite that forges the mtime back AND edits only the unsampled middle
  of a large file can be invisible to the content-rule memo. Detecting
  that would need a full-content hash of every file on every scan, which
  the walk deliberately does not pay.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "StagedScan",
    "clear_staged_scan_cache",
    "scan_staged_tree",
]


@dataclass(frozen=True)
class StagedScan:
    """Everything one walk of a staged tree knows.

    ``files`` is sorted the way ``sorted(root.rglob("*"))`` sorts, files
    only, so a caller that used to sort the glob itself gets the same
    order. ``rel_paths`` are the posix paths relative to ``root`` (the
    inventory's own ``path`` form) and ``names`` the basenames, for the
    "the server did not keep subfolders" fallback.
    """

    root: Path
    files: tuple[Path, ...]
    rel_paths: frozenset[str]
    names: frozenset[str]
    total_bytes: int
    newest_mtime_ns: int
    #: blake2b over (rel path, size, mtime/ctime, head+tail sample) of every
    #: file — see _tree_fingerprint. Empty string when nothing is staged.
    fingerprint: str = ""
    #: Non-empty when the walk itself failed (dv-75ux): the scan is
    #: incomplete, NOT "nothing staged". Carries the exception type only —
    #: never a filesystem path. Empty for a normal (possibly empty) scan.
    error: str = ""

    @property
    def count(self) -> int:
        """How many files the walk found."""
        return len(self.files)

    @property
    def signature(self) -> tuple[int, int, int, str] | None:
        """(count, bytes, newest mtime, fingerprint), or None when empty.

        The content-rule memo keys on this, so it has to notice same-size
        in-place rewrites — including ones whose mtime was left or set back,
        which (count, bytes, newest mtime) alone cannot see.
        """
        if not self.files or self.error:
            return None
        return (len(self.files), self.total_bytes, self.newest_mtime_ns, self.fingerprint)

    def is_staged(self, inventory_path: str) -> bool:
        """Whether an inventory path is on disk, by path then by basename."""
        if not inventory_path:
            return False
        if inventory_path in self.rel_paths:
            return True
        base = Path(inventory_path).name
        return bool(base) and base in self.names


#: One scan per root, replaced by the refresh that changed the tree. Bounded:
#: a long session opens many datasets and each scan holds every staged path,
#: so only the most recently used roots are kept.
_CACHE: dict[str, StagedScan] = {}

_MAX_CACHED_ROOTS = 8


def scan_staged_tree(root: Any, *, refresh: bool = False) -> StagedScan:
    """Walk ``root`` once and share the result (dv-t5b7 part B).

    ``refresh=True`` is the open/refresh entry point: it walks again and
    replaces what the next callers will read. Every other call is a cache
    read, and a cache miss (a first open, a root nobody has walked) walks
    once. A root that is not a directory scans as empty.
    """
    path = Path(str(root))
    key = str(path)
    if not refresh:
        cached = _CACHE.get(key)
        if cached is not None:
            # Most recently used goes last, so the cache keeps the dataset
            # the curator is working on.
            _CACHE[key] = _CACHE.pop(key)
            return cached
    scan = _walk(path)
    _CACHE[key] = scan
    while len(_CACHE) > _MAX_CACHED_ROOTS:
        _CACHE.pop(next(iter(_CACHE)))
    return scan


def clear_staged_scan_cache() -> None:
    """Drop every remembered scan (tests, and a workspace swap)."""
    _CACHE.clear()


# Bytes sampled from the head and the tail of each file for the tree
# fingerprint. Small enough to cost nothing next to the walk itself,
# large enough that an in-place edit hiding between the two ends is the
# only miss — and such an edit still shows up via mtime/ctime on every
# platform that has a change time.
_FINGERPRINT_SAMPLE = 4096


def _file_fingerprint(path: Path, size: int) -> str:
    """Cheap content signal: size + head + tail of one file."""
    digest = hashlib.blake2b(digest_size=16)
    digest.update(str(size).encode("ascii"))
    try:
        with open(path, "rb") as handle:
            head = handle.read(_FINGERPRINT_SAMPLE)
            digest.update(head)
            if size > 2 * _FINGERPRINT_SAMPLE:
                try:
                    handle.seek(max(_FINGERPRINT_SAMPLE, size - _FINGERPRINT_SAMPLE))
                    digest.update(handle.read(_FINGERPRINT_SAMPLE))
                except OSError:
                    pass
    except OSError:
        # Unreadable files still distinguish themselves by size.
        digest.update(b"<unreadable>")
    return digest.hexdigest()


def _walk(root: Path) -> StagedScan:
    """Walk the tree: files, relative paths, names, bytes and newest mtime."""
    files: list[Path] = []
    rel_paths: set[str] = set()
    names: set[str] = set()
    total = 0
    newest = 0
    fingerprint = hashlib.blake2b(digest_size=16)
    try:
        if not root.is_dir():
            return StagedScan(root, (), frozenset(), frozenset(), 0, 0)
        for p in sorted(root.rglob("*")):
            try:
                # Symlinks are skipped (dv-75ux), mirroring
                # engine.runner.collect_files: a staged link could read
                # outside the staged root.
                if p.is_symlink() or not p.is_file():
                    continue
                st = p.stat()
            except OSError:
                continue
            files.append(p)
            names.add(p.name)
            total += st.st_size
            if st.st_mtime_ns > newest:
                newest = st.st_mtime_ns
            rel = None
            try:
                rel = p.relative_to(root).as_posix()
            except (ValueError, OSError):
                pass
            if rel is not None:
                rel_paths.add(rel)
            fingerprint.update((rel or p.name).encode("utf-8", errors="surrogateescape"))
            fingerprint.update(b"\x00")
            fingerprint.update(str(st.st_size).encode("ascii"))
            fingerprint.update(b"\x00")
            fingerprint.update(str(st.st_mtime_ns).encode("ascii"))
            fingerprint.update(b"\x00")
            fingerprint.update(str(st.st_ctime_ns).encode("ascii"))
            fingerprint.update(b"\x00")
            fingerprint.update(_file_fingerprint(p, st.st_size).encode("ascii"))
            fingerprint.update(b"\x00")
    except OSError as exc:
        # Never a normal empty scan (dv-75ux): an explicit error the
        # caller surfaces as unknown/incomplete. Type only — a path in
        # the message could leak the workspace layout to a report.
        return StagedScan(
            root,
            (),
            frozenset(),
            frozenset(),
            0,
            0,
            error=f"staged scan failed ({type(exc).__name__})",
        )
    return StagedScan(
        root,
        tuple(files),
        frozenset(rel_paths),
        frozenset(names),
        total,
        newest,
        fingerprint.hexdigest(),
    )
