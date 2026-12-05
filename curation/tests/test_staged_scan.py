"""One walk of a staged tree, shared by every caller (dv-t5b7 part B).

The header card, the File Manifest and the content rules all ask the same
directory the same questions. The helper walks once per refresh and the
rest of the refresh reads the result: these tests pin the scan's shape and
that a refresh re-walks while a plain read does not.
"""

from pathlib import Path
from typing import Any

import curation.staged_scan as ss


def _tree(root: Path) -> None:
    (root / "sub").mkdir(parents=True)
    (root / "a.csv").write_text("alpha", encoding="utf-8")
    (root / "sub" / "b.txt").write_text("bravo!!", encoding="utf-8")


def test_scan_collects_files_paths_names_and_sizes(tmp_path):
    _tree(tmp_path)
    scan = ss.scan_staged_tree(tmp_path, refresh=True)

    assert scan.count == 2
    assert [p.name for p in scan.files] == ["a.csv", "b.txt"]
    assert scan.rel_paths == frozenset({"a.csv", "sub/b.txt"})
    assert scan.names == frozenset({"a.csv", "b.txt"})
    assert scan.total_bytes == len("alpha") + len("bravo!!")
    assert scan.newest_mtime_ns > 0
    assert scan.signature == (2, scan.total_bytes, scan.newest_mtime_ns)


def test_missing_root_scans_empty(tmp_path):
    scan = ss.scan_staged_tree(tmp_path / "missing", refresh=True)

    assert scan.count == 0
    assert scan.files == ()
    assert scan.signature is None
    assert not scan.is_staged("a.csv")


def test_is_staged_matches_by_path_then_basename(tmp_path):
    _tree(tmp_path)
    scan = ss.scan_staged_tree(tmp_path, refresh=True)

    assert scan.is_staged("sub/b.txt")
    assert scan.is_staged("b.txt")  # server bundles flatten subfolders
    assert not scan.is_staged("c.csv")
    assert not scan.is_staged("")


def test_a_plain_read_reuses_the_walk_and_a_refresh_rewalks(tmp_path, monkeypatch):
    _tree(tmp_path)
    walks: list[Path] = []
    real = ss._walk

    def spy(root: Path) -> ss.StagedScan:
        walks.append(root)
        return real(root)

    monkeypatch.setattr(ss, "_walk", spy)

    first = ss.scan_staged_tree(tmp_path, refresh=True)
    assert len(walks) == 1
    # The manifest, the header card and the rules all read the same scan.
    assert ss.scan_staged_tree(tmp_path) is first
    assert ss.scan_staged_tree(tmp_path) is first
    assert len(walks) == 1

    (tmp_path / "c.csv").write_text("charlie", encoding="utf-8")
    second = ss.scan_staged_tree(tmp_path, refresh=True)
    assert len(walks) == 2
    assert second.count == 3
    assert second is not first
    # The next plain read sees the refreshed tree.
    assert ss.scan_staged_tree(tmp_path).count == 3


def test_clear_cache_forces_a_walk(tmp_path, monkeypatch):
    _tree(tmp_path)
    walks: list[Path] = []
    real = ss._walk

    def spy(root: Path) -> ss.StagedScan:
        walks.append(root)
        return real(root)

    monkeypatch.setattr(ss, "_walk", spy)
    ss.scan_staged_tree(tmp_path, refresh=True)
    ss.clear_staged_scan_cache()
    ss.scan_staged_tree(tmp_path)
    assert len(walks) == 2


def test_the_cache_keeps_only_the_most_recent_roots(tmp_path, monkeypatch):
    """A long session opens many datasets; the scan cache stays bounded."""
    ss.clear_staged_scan_cache()
    roots = []
    for index in range(ss._MAX_CACHED_ROOTS + 4):
        root = tmp_path / f"ds{index}"
        root.mkdir()
        (root / "a.csv").write_text("x", encoding="utf-8")
        roots.append(root)
        ss.scan_staged_tree(root, refresh=True)

    assert len(ss._CACHE) == ss._MAX_CACHED_ROOTS
    # The oldest roots were dropped; the newest is still remembered.
    assert str(roots[-1]) in ss._CACHE
    assert str(roots[0]) not in ss._CACHE
    # A plain read of a dropped root walks again (and is remembered).
    walks: list[Path] = []
    real = ss._walk

    def spy(root: Path) -> ss.StagedScan:
        walks.append(root)
        return real(root)

    monkeypatch.setattr(ss, "_walk", spy)
    ss.scan_staged_tree(roots[0])
    assert walks == [roots[0]]


def test_content_rules_read_the_shared_scan(tmp_path, monkeypatch):
    """Two content rules, one walk: the rules never touch the disk again."""
    from curation import review_rules as rr

    _tree(tmp_path)
    walks: list[Path] = []
    real = ss._walk

    def spy(root: Path) -> ss.StagedScan:
        walks.append(root)
        return real(root)

    monkeypatch.setattr(ss, "_walk", spy)
    monkeypatch.setattr(rr, "_CONTENT_MEMO", {})

    def rule(pattern: str) -> dict[str, Any]:
        return {
            "id": pattern,
            "label": pattern,
            "level": "required",
            "requirement": "R",
            "scope": ["file-content"],
            "match": "substring",
            "pattern": pattern,
            "case_sensitive": False,
            "response_template": "",
        }

    # The refresh the dataset open already did.
    ss.scan_staged_tree(tmp_path, refresh=True)
    assert len(walks) == 1

    assert rr.evaluate_content_rule(rule("alpha"), {}, [], staged_dir=tmp_path)["status"] == (
        "complete"
    )
    assert rr.evaluate_content_rule(rule("bravo"), {}, [], staged_dir=tmp_path)["status"] == (
        "complete"
    )
    assert rr.evaluate_content_rule(rule("nope"), {}, [], staged_dir=tmp_path)["status"] == (
        "incomplete"
    )
    assert len(walks) == 1  # every rule read the one scan
