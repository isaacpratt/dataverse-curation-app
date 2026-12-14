"""Download-manager hardening from the December audit wave (dv-o8cd).

Originals stream to ``dest + ".part"`` and publish only after a size check;
a relative workspace must not turn a successful download into a recorded
failure; enrichment patch/pool failures are logged, not swallowed; zip
extraction is capped; and ``dataset_dir`` cannot collide on a shared
120-char prefix or name a Windows device.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

import pytest

import curation.applog as applog
from curation.download_manager import DownloadManager

PID = "doi:10.5072/FK2/HARDEN"

INV = [
    {
        "tabular": True,
        "id": "7",
        "original_name": "a.sav",
        "path": "a.tab",
        "original_size": 11,
    }
]


class _WritingClient:
    """Writes fixed bytes to whatever dest it is given, then optionally raises."""

    def __init__(self, payload: bytes, exc: Exception | None = None) -> None:
        self._payload = payload
        self._exc = exc
        self.seen_dest: Path | None = None

    def download_datafile_original(self, file_id: str, dest: Path, **_kw: Any) -> Path:
        self.seen_dest = Path(dest)
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(self._payload)
        if self._exc is not None:
            raise self._exc
        return Path(dest)


def test_truncated_stream_leaves_no_final_file_and_no_part(tmp_path: Path) -> None:
    client = _WritingClient(b"12345", RuntimeError("connection killed mid-stream"))
    mgr = DownloadManager(client, tmp_path)
    staged = mgr.download_originals(PID, inventory=INV, max_workers=1)
    final = mgr.files_dir(PID) / "a.sav"
    assert staged == []
    assert mgr.original_failures, "the failure is recorded"
    assert not final.exists(), "a truncated stream must never publish at the final path"
    assert not Path(str(final) + ".part").exists(), "the .part is cleaned up at any size"
    assert client.seen_dest is not None
    assert str(client.seen_dest).endswith(".part")


def test_successful_original_publishes_via_replace(tmp_path: Path) -> None:
    client = _WritingClient(b"hello world")  # exactly original_size
    mgr = DownloadManager(client, tmp_path)
    staged = mgr.download_originals(PID, inventory=INV, max_workers=1)
    final = mgr.files_dir(PID) / "a.sav"
    assert staged == ["a.sav"]
    assert final.read_bytes() == b"hello world"
    assert not Path(str(final) + ".part").exists()


def test_size_mismatch_never_publishes(tmp_path: Path) -> None:
    client = _WritingClient(b"short")  # 5 bytes, inventory says 11
    mgr = DownloadManager(client, tmp_path)
    staged = mgr.download_originals(PID, inventory=INV, max_workers=1)
    assert staged == []
    assert not (mgr.files_dir(PID) / "a.sav").exists()
    assert mgr.original_failures
    assert "size mismatch" in str(mgr.original_failures[0]["error"])


def test_empty_original_with_unknown_size_is_a_failure(tmp_path: Path) -> None:
    inv = [{"tabular": True, "id": "7", "original_name": "a.sav", "path": "a.tab"}]
    client = _WritingClient(b"")
    mgr = DownloadManager(client, tmp_path)
    staged = mgr.download_originals(PID, inventory=inv, max_workers=1)
    assert staged == []
    assert not (mgr.files_dir(PID) / "a.sav").exists()


def test_zero_byte_staged_file_with_unknown_size_reports_missing(tmp_path: Path) -> None:
    mgr = DownloadManager(_WritingClient(b""), tmp_path)
    files_dir = mgr.files_dir(PID)
    files_dir.mkdir(parents=True, exist_ok=True)
    (files_dir / "data.csv").write_bytes(b"")
    inv = [{"path": "data.csv"}]  # no size known
    assert mgr.missing_files(PID, inv) == ["data.csv"]
    (files_dir / "data.csv").write_bytes(b"x")
    assert mgr.missing_files(PID, inv) == []


def test_relative_workspace_download_records_no_phantom_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    client = _WritingClient(b"hello world")
    mgr = DownloadManager(client, Path("relws"))
    staged = mgr.download_originals(PID, inventory=INV, max_workers=1)
    assert staged == ["a.sav"]
    assert mgr.original_failures == [], "relative root must not fail a good download"
    assert (tmp_path / "relws").exists()


def test_enrichment_patch_failure_is_logged_with_pid(monkeypatch: pytest.MonkeyPatch) -> None:
    import curation.client.downloads as downloads

    def _boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("patch exploded")

    monkeypatch.setattr(downloads, "_mark_readable", _boom)
    from curation.tests.test_enrichment import _entry, _StubClient, _thin, _version_doc

    pid = "doi:10.5072/FK2/PATCHFAIL"
    client = _StubClient({pid: _version_doc([_entry("a.csv", 5)])})
    rows = [_thin(pid)]
    applog.clear()
    try:
        stats = client.enrich_datasets_with_inventory(rows, max_workers=1)
        text = "\n".join(applog.lines())
    finally:
        applog.clear()
    assert stats["attempted"] == 1  # counts semantics unchanged
    assert pid in text
    assert "Enrichment patch failed" in text


def test_enrichment_outer_failure_is_logged(monkeypatch: pytest.MonkeyPatch) -> None:
    class _BoomPool:
        def __init__(self, *a: Any, **k: Any) -> None:
            raise RuntimeError("pool exploded")

    monkeypatch.setattr("concurrent.futures.ThreadPoolExecutor", _BoomPool)
    from curation.tests.test_enrichment import _entry, _StubClient, _thin, _version_doc

    pid = "doi:10.5072/FK2/POOLFAIL"
    client = _StubClient({pid: _version_doc([_entry("a.csv", 5)])})
    rows = [_thin(pid)]
    applog.clear()
    try:
        stats = client.enrich_datasets_with_inventory(rows, max_workers=1)
        text = "\n".join(applog.lines())
    finally:
        applog.clear()
    assert stats["attempted"] == 0  # counts semantics unchanged
    assert "Enrichment pool failed" in text


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    import io

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_zip_bomb_exceeding_extraction_cap_aborts(tmp_path: Path) -> None:
    # 32 MiB of zeros compresses to a few tens of KB — past the 16 MiB floor
    # cap even though the compressed bundle is tiny.
    bundle = tmp_path / "bomb.zip"
    bundle.write_bytes(_zip_bytes({"big.bin": b"\x00" * (32 * 1024 * 1024)}))
    dest = tmp_path / "out"
    with pytest.raises(RuntimeError, match="extracted size exceeds"):
        DownloadManager._safe_extract(bundle, dest)


def test_zip_member_count_cap_aborts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import curation.download_manager as dm

    monkeypatch.setattr(dm, "_MAX_ZIP_MEMBERS", 3)
    bundle = tmp_path / "many.zip"
    bundle.write_bytes(_zip_bytes({f"f{i}.txt": b"x" for i in range(5)}))
    with pytest.raises(RuntimeError, match="entries exceeds"):
        DownloadManager._safe_extract(bundle, tmp_path / "out")


def test_normal_zip_still_extracts(tmp_path: Path) -> None:
    bundle = tmp_path / "ok.zip"
    bundle.write_bytes(_zip_bytes({"sub/a.txt": b"hello", "b.txt": b"world"}))
    dest = tmp_path / "out"
    DownloadManager._safe_extract(bundle, dest)
    assert (dest / "sub" / "a.txt").read_bytes() == b"hello"
    assert (dest / "b.txt").read_bytes() == b"world"


def test_dataset_dir_long_pids_sharing_prefix_do_not_collide(tmp_path: Path) -> None:
    mgr = DownloadManager(_WritingClient(b""), tmp_path)
    prefix = "doi:10.5072/FK2/" + "A" * 130
    first = mgr.dataset_dir(prefix + "1")
    second = mgr.dataset_dir(prefix + "2")
    assert first != second
    assert len(first.name) <= 120


def test_dataset_dir_rejects_windows_reserved_names(tmp_path: Path) -> None:
    mgr = DownloadManager(_WritingClient(b""), tmp_path)
    for reserved in ("CON", "con.txt", "NUL", "LPT1", "aux"):
        name = mgr.dataset_dir(reserved).name
        stem = name.split(".", 1)[0].upper()
        assert stem not in {
            "CON",
            "PRN",
            "AUX",
            "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10)),
        }, reserved
