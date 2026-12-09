"""Regression tests for dv-ku4r: monotonic download progress.

The bundle download and the per-file originals each report their own
cumulative byte count, which restarts at zero per stream. The download
manager aggregates them into one run-wide, never-decreasing counter, and
the worker's progress ring consumes that counter against the quote total
known up front. Before the fix, the ring jumped backwards every time a
new original stream started.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any, cast

from curation.client import DataverseClient
from curation.download_manager import _CumulativeProgress
from ui.workers import DownloadWorker

_PID = "doi:10.5072/FK2/PROGRESS"
_ORIGINAL_BYTES = 60


def _chunk_stream(dest: Path, data: bytes, chunk: int, progress: Any) -> None:
    sent = 0
    with open(dest, "wb") as handle:
        for offset in range(0, len(data), chunk):
            piece = data[offset : offset + chunk]
            handle.write(piece)
            sent += len(piece)
            if progress is not None:
                progress(sent)


class _FakeClient:
    """Streams a real zip bundle, then per-file originals, like Dataverse."""

    def __init__(self) -> None:
        self.bundle_bytes = 0
        self.original_bytes = 0

    def get_file_inventory(self, _pid: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = [
            {
                "path": f"data{i}.tab",
                "size_bytes": 1500,
                "tabular": True,
                "original_name": f"data{i}.sav",
                "original_size": _ORIGINAL_BYTES,
                "id": str(i),
            }
            for i in range(1, 3)
        ]
        # A large non-tabular file keeps the quote total well above what the
        # tiny fake bundle delivers, so the fractions climb gradually
        # instead of pinning at 1.0.
        items.append({"path": "big.bin", "size_bytes": 100_000, "tabular": False})
        return items

    def download_dataset_zip(
        self,
        _identifier: str,
        dest: Path,
        version: str = "draft",
        progress: Any = None,
        is_cancelled: Any = None,
        guestbook_response: Any = None,
    ) -> Path:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for i in range(1, 3):
                zf.writestr(f"data{i}.tab", bytes(range(256)) * 6)
        payload = buf.getvalue()
        self.bundle_bytes = len(payload)
        _chunk_stream(dest, payload, 512, progress)
        return dest

    def download_datafile_original(
        self,
        file_id: str,
        dest: Path,
        progress: Any = None,
        is_cancelled: Any = None,
    ) -> Path:
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        payload = bytes([int(file_id)]) * _ORIGINAL_BYTES
        self.original_bytes += len(payload)
        _chunk_stream(dest, payload, 7, progress)
        return dest


def test_cumulative_progress_aggregates_streams() -> None:
    emitted: list[int] = []
    agg = _CumulativeProgress(emitted.append)
    stream_a, stream_b = agg.stream(), agg.stream()
    stream_a(30)
    stream_a(50)
    stream_b(10)
    stream_b(25)
    # A retry restarts a stream at 0: already-counted bytes must not be
    # counted again, and the total must never go backwards.
    stream_a(0)
    stream_a(20)
    stream_a(50)
    stream_b(25)
    assert emitted == sorted(emitted)
    assert emitted[-1] == 75


def test_download_progress_is_monotonic_and_ends_at_one(qapp: Any, tmp_path: Path) -> None:
    client = _FakeClient()
    worker = DownloadWorker(
        cast(DataverseClient, client),
        tmp_path,
        _PID,
    )
    byte_counts: list[int] = []
    fractions: list[float] = []
    errors: list[str] = []
    worker.progress.connect(byte_counts.append)
    worker.progressFraction.connect(fractions.append)
    worker.error.connect(errors.append)
    # Run on the real worker thread, like production: every signal is then
    # queued FIFO to this thread, which is what the ring consumer sees.
    from PySide6.QtCore import QEventLoop

    loop = QEventLoop()
    worker.finished.connect(loop.quit)
    worker.error.connect(loop.quit)
    worker.cancelled.connect(loop.quit)
    worker.start()
    loop.exec()

    assert not errors, f"download failed: {errors}"

    assert byte_counts, "expected byte progress to be emitted"
    assert byte_counts == sorted(byte_counts), "byte signal must never decrease"
    assert byte_counts[-1] == client.bundle_bytes + client.original_bytes

    assert fractions, "expected ring fractions to be emitted"
    assert all(0.0 <= f <= 1.0 for f in fractions)
    assert fractions == sorted(fractions), "ring fraction must never decrease"
    assert fractions[-1] == 1.0
