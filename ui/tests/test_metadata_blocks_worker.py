"""A failed metadata catalog fetch must never become a persisted empty catalog."""

from pathlib import Path
from typing import Any

import requests

from curation.client import DataverseClient, write_metadata_fields_cache
from ui.workers import MetadataBlocksWorker


def test_failed_catalog_fetch_emits_error_and_writes_no_cache(
    qapp: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    response = requests.Response()
    response.status_code = 403
    response.url = "https://demo.test/api/metadatablocks"
    response._content = b'{"status":"ERROR","message":"User with token abc is invalid."}'

    def fail_fetch(self: Any) -> list[dict[str, Any]]:
        raise requests.HTTPError("403 forbidden", response=response)

    monkeypatch.setattr(DataverseClient, "fetch_metadata_field_catalog", fail_fetch)
    worker = MetadataBlocksWorker("https://demo.test", "bad-token", tmp_path)
    errors: list[str] = []
    worker.error.connect(errors.append)
    worker.run()

    assert errors
    assert "403" in errors[0]
    assert not (tmp_path / "metadatablocks_cache.json").exists()


def test_successful_empty_catalog_is_a_cache_hit(
    qapp: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    write_metadata_fields_cache(tmp_path, "https://demo.test", [])

    def unexpected_fetch(self: Any) -> list[dict[str, Any]]:
        raise AssertionError("a fresh empty catalog must not trigger a network fetch")

    monkeypatch.setattr(DataverseClient, "fetch_metadata_field_catalog", unexpected_fetch)
    worker = MetadataBlocksWorker("https://demo.test", "token", tmp_path)
    finished: list[list[dict[str, Any]]] = []
    worker.finished.connect(finished.append)
    worker.run()

    assert finished == [[]]
