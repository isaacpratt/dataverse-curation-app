"""Disk caches: concurrent writers must not lose each other's slot.

Pre-fix, both cache writers did read-modify-write on the shared JSON
file with no lock, so two threads writing different slots could each
read the same old file and the second rename would silently drop the
first's slot. The test forces both writers to be inside the read phase
at the same time (a barrier on the file read), which is what made the
lost update deterministic rather than scheduler luck. On the fixed code
the read happens inside a lock, so the barrier times out and the
writers serialize instead. No sleeps in the assertion path.
"""

from __future__ import annotations

import json
import threading
from typing import Any
from pathlib import Path

import pytest

import curation.client.caches as caches


def _gated_read_factory(barrier: threading.Barrier):
    real_read_text = Path.read_text

    def gated_read_text(self: Path, *args: Any, **kwargs: Any):  # noqa: ANN401
        try:
            barrier.wait(timeout=0.5)
        except threading.BrokenBarrierError:
            # Post-fix the second writer never reaches here while the first
            # holds the lock; the timeout just lets it proceed.
            pass
        return real_read_text(self, *args, **kwargs)

    return gated_read_text


def _run_both(first: Any, second: Any) -> list[BaseException]:
    errors: list[BaseException] = []

    def run(fn: Any) -> None:
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001 - collected for the assert
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(fn,)) for fn in (first, second)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
        assert not t.is_alive()
    return errors


def test_concurrent_label_writes_keep_both_slots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    barrier = threading.Barrier(2)
    monkeypatch.setattr(Path, "read_text", _gated_read_factory(barrier))

    errors = _run_both(
        lambda: caches.write_allowed_labels_cache(tmp_path, "https://demo.test", "alpha", ["A"], "tok"),
        lambda: caches.write_allowed_labels_cache(tmp_path, "https://demo.test", "beta", ["B"], "tok"),
    )
    assert errors == []

    raw = json.loads((tmp_path / "curation_labels.json").read_text(encoding="utf-8"))
    assert len(raw) == 2
    assert caches.read_allowed_labels_cache(tmp_path, "https://demo.test", "alpha", "tok") == ["A"]
    assert caches.read_allowed_labels_cache(tmp_path, "https://demo.test", "beta", "tok") == ["B"]


def test_concurrent_metadata_fields_writes_keep_both_slots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    barrier = threading.Barrier(2)
    monkeypatch.setattr(Path, "read_text", _gated_read_factory(barrier))

    errors = _run_both(
        lambda: caches.write_metadata_fields_cache(
            tmp_path, "https://a.test", [{"field": "title"}]
        ),
        lambda: caches.write_metadata_fields_cache(
            tmp_path, "https://b.test", [{"field": "subject"}]
        ),
    )
    assert errors == []

    raw = json.loads((tmp_path / "metadatablocks_cache.json").read_text(encoding="utf-8"))
    assert len(raw) == 2
    assert caches.read_metadata_fields_cache(tmp_path, "https://a.test") == [{"field": "title"}]
    assert caches.read_metadata_fields_cache(tmp_path, "https://b.test") == [{"field": "subject"}]
