"""One walk of a staged tree, shared by every caller (dv-t5b7 part B).

The header card, the File Manifest and the content rules all ask the same
directory the same questions. The helper walks once per refresh and the
rest of the refresh reads the result: these tests pin the scan's shape and
that a refresh re-walks while a plain read does not.
"""

from pathlib import Path
from typing import Any

import pytest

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
    assert scan.signature is not None
    count, total_bytes, newest, fingerprint = scan.signature
    assert (count, total_bytes, newest) == (2, scan.total_bytes, scan.newest_mtime_ns)
    assert fingerprint


def test_same_size_rewrite_with_forged_mtime_changes_the_signature(tmp_path):
    """Same-size rewrite invalidates the cache.

    Even when the mtime is set back (rsync -a, restored backups).
    """
    target = tmp_path / "data.bin"
    target.write_bytes(b"AAAA-original")
    before = target.stat()
    first = ss.scan_staged_tree(tmp_path, refresh=True).signature

    target.write_bytes(b"BBBB-rewritte")  # same length as AAAA-original
    assert target.stat().st_size == before.st_size
    # Forge mtime back to what it was, so (count, bytes, newest mtime)
    # alone cannot tell the rewrite happened.
    import os

    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
    second = ss.scan_staged_tree(tmp_path, refresh=True).signature

    assert first is not None
    assert second is not None
    assert first[:3] == second[:3]  # the old signature fields are identical
    assert second != first  # the fingerprint saw the rewrite


def test_rename_only_change_invalidates_the_signature(tmp_path):
    (tmp_path / "a.csv").write_text("alpha", encoding="utf-8")
    first = ss.scan_staged_tree(tmp_path, refresh=True).signature
    (tmp_path / "a.csv").rename(tmp_path / "b.csv")
    second = ss.scan_staged_tree(tmp_path, refresh=True).signature
    assert first is not None
    assert second is not None
    assert second != first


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


def test_symlinked_file_is_absent_from_scan_and_content_rules(tmp_path: Path) -> None:
    """A staged symlink pointing outside must never be read (dv-75ux)."""
    from curation import review_rules as rr

    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.txt"
    secret.write_text("TOPSECRET-CONTENT", encoding="utf-8")
    staged = tmp_path / "staged"
    staged.mkdir()
    (staged / "real.txt").write_text("public", encoding="utf-8")
    try:
        (staged / "link.txt").symlink_to(secret)
    except OSError:
        pytest.skip("symlinks unavailable")

    scan = ss.scan_staged_tree(staged, refresh=True)
    assert [p.name for p in scan.files] == ["real.txt"]
    assert "link.txt" not in scan.rel_paths
    assert not scan.is_staged("link.txt")

    rr._CONTENT_MEMO.clear()
    rule = {
        "id": "secret-rule",
        "label": "secret",
        "level": "required",
        "requirement": "R",
        "scope": ["file-content"],
        "match": "substring",
        "pattern": "TOPSECRET",
        "case_sensitive": False,
        "response_template": "",
    }
    result = rr.evaluate_content_rule(rule, {}, [], staged_dir=staged)
    assert result["status"] == "incomplete"  # never reads through the link


def test_walk_oserror_is_an_error_scan_not_an_empty_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing walk is explicit and carries no path (dv-75ux)."""
    _tree(tmp_path)

    def _boom(self: Path, *args: Any, **kwargs: Any) -> Any:
        raise OSError("cannot read /secret/workspace/path")

    monkeypatch.setattr(Path, "rglob", _boom)
    scan = ss.scan_staged_tree(tmp_path, refresh=True)
    assert scan.error
    assert "OSError" in scan.error
    assert "/secret" not in scan.error
    assert scan.count == 0
    assert scan.signature is None

    # The content rules surface it as unknown, not "nothing staged".
    from curation import review_rules as rr

    rr._CONTENT_MEMO.clear()
    rule = {
        "id": "r",
        "label": "r",
        "level": "required",
        "requirement": "R",
        "scope": ["file-content"],
        "match": "substring",
        "pattern": "alpha",
        "case_sensitive": False,
        "response_template": "",
    }
    outcome = rr.evaluate_content_rule(rule, {}, [], staged_dir=tmp_path)
    assert outcome["pending"] is True  # unknown, never a normal incomplete
    assert "staged scan failed" in outcome["value"]


def test_missing_root_is_a_normal_empty_scan_not_an_error(tmp_path: Path) -> None:
    scan = ss.scan_staged_tree(tmp_path / "missing", refresh=True)
    assert scan.error == ""
    assert scan.count == 0
