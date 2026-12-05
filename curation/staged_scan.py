"""One walk of a staged dataset tree, shared by every caller (dv-t5b7 part B).

Opening or refreshing a dataset asks the same questions of the staged
directory from three places:

* the Dataset-checks card - which files will the checks run on
  (``ui/dataset/header_section.py``),
* the File Manifest - which inventory paths are on disk, and the staged
  listing itself when no inventory was ever loaded
  (``ui/dataset/files_section.py``),
* the content rules - how many files, how many bytes, the newest mtime,
  and the files themselves (``curation/review_rules.py``).

Each of them used to walk the tree on its own, so one open walked the same
directory three to five times. :func:`scan_staged_tree` walks once and
remembers the result per root: the refresh that changed the tree asks with
``refresh=True``, and every other caller in that refresh reads the same
scan without touching the disk again.

Qt-free on purpose: the core may not import the view, and the view is one
of the callers.
"""

from __future__ import annotations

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

    @property
    def count(self) -> int:
        """How many files the walk found."""
        return len(self.files)

    @property
    def signature(self) -> tuple[int, int, int] | None:
        """(count, bytes, newest mtime), or None when nothing is staged.

        The content-rule memo keys on this, so it has to be the same
        fingerprint the rules used when they walked the tree themselves.
        """
        if not self.files:
            return None
        return (len(self.files), self.total_bytes, self.newest_mtime_ns)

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


def _walk(root: Path) -> StagedScan:
    """Walk the tree: files, relative paths, names, bytes and newest mtime."""
    files: list[Path] = []
    rel_paths: set[str] = set()
    names: set[str] = set()
    total = 0
    newest = 0
    try:
        if not root.is_dir():
            return StagedScan(root, (), frozenset(), frozenset(), 0, 0)
        for p in sorted(root.rglob("*")):
            try:
                if not p.is_file():
                    continue
                st = p.stat()
            except OSError:
                continue
            files.append(p)
            names.add(p.name)
            total += st.st_size
            if st.st_mtime_ns > newest:
                newest = st.st_mtime_ns
            try:
                rel_paths.add(p.relative_to(root).as_posix())
            except (ValueError, OSError):
                continue
    except OSError:
        return StagedScan(root, (), frozenset(), frozenset(), 0, 0)
    return StagedScan(root, tuple(files), frozenset(rel_paths), frozenset(names), total, newest)
