"""Settings "Check connection" must judge the API token (dv-oq4q).

Regression: the probe used to GET the public ``/api/info/version`` with
no key at all, so an invalid token still earned the check mark and the
"Connected" verdict. These tests drive the real pane through a fake
DataverseClient (the HTTP layer is faked one level below it in
``curation/tests/test_token_check.py``) and assert the verdict, the
distinct failure wording, the known-rejected save block, and the
worker-level gates that keep authenticated work from continuing.
"""

from __future__ import annotations

from typing import Any, ClassVar

import pytest


def _fake_client_class(result: tuple[str, int, str], made: list[dict[str, Any]]):
    class _FakeClient:
        def __init__(self, base_url: str, api_token: str, timeout: float = 120) -> None:
            made.append({"base_url": base_url, "api_token": api_token, "timeout": timeout})

        def check_api_token(self) -> tuple[str, int, str]:
            return result

        def get_me(self) -> dict[str, Any]:
            return {
                "identifier": "curator1",
                "displayName": "Ada Curator",
                "superuser": False,
                "affiliation": "Example U",
            }

        def get_collection_roles(self, alias: str) -> None:
            return None

    return _FakeClient


class _VersionResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return {"data": {"version": "6.5"}}


@pytest.fixture
def pane(qapp, tmp_path, monkeypatch):
    from curation.config import Config
    from ui.settings_dialog import SettingsPane

    monkeypatch.setattr(SettingsPane, "_start_probe_worker", lambda self: None)
    monkeypatch.setattr(SettingsPane, "_apply_theme", lambda self: None)
    cfg = Config()
    cfg.dataverse.base_url = "https://demo.borealisdata.ca"
    cfg.dataverse.api_token = ""
    cfg.dataverse.collection = ""
    cfg.app.workspace = tmp_path
    widget = SettingsPane(cfg)
    yield widget
    widget.deleteLater()


def _run_test_connection(pane: Any, qtbot: Any) -> None:
    pane._test_connection()
    if pane._shell_worker is not None:
        qtbot.waitUntil(lambda: pane._shell_worker is None, timeout=5000)


def _arm(
    pane: Any,
    monkeypatch: Any,
    result: tuple[str, int, str],
    made: list[dict[str, Any]],
) -> None:
    import ui.settings_dialog as settings_module

    monkeypatch.setattr(settings_module, "DataverseClient", _fake_client_class(result, made))
    monkeypatch.setattr(
        "ui.settings_dialog.requests.get",
        lambda url, timeout=None: _VersionResponse(),
    )
    pane._autosave_timer.stop()


@pytest.mark.parametrize("status", [401, 403])
def test_invalid_token_fails_without_connected_verdict(pane, qtbot, monkeypatch, status):
    made: list[dict[str, Any]] = []
    _arm(pane, monkeypatch, ("invalid", status, ""), made)
    pane.url_edit.setText("https://demo.borealisdata.ca")
    pane.token_edit.setText("bad-token")
    pane._autosave_timer.stop()

    _run_test_connection(pane, qtbot)

    assert made
    assert made[0]["api_token"] == "bad-token"
    assert pane._conn_status.objectName() == "DangerMD"
    text = pane._conn_status.text()
    assert "rejected" in text.lower(), text
    assert str(status) in text
    assert "Connected" not in text
    assert "Connected" not in pane._conn_status.toolTip()
    assert not pane._conn_icon.isHidden()


def test_valid_token_shows_connected_with_version(pane, qtbot, monkeypatch):
    _arm(pane, monkeypatch, ("valid", 200, ""), [])
    pane.url_edit.setText("https://demo.borealisdata.ca")
    pane.token_edit.setText("good-token")
    pane._autosave_timer.stop()

    _run_test_connection(pane, qtbot)

    assert pane._conn_status.objectName() == "SuccessMD"
    assert "Connected to https://demo.borealisdata.ca" in pane._conn_status.text()
    # The version rides the second line, which the verdict shows as tooltip.
    assert "6.5" in pane._conn_status.toolTip()


def test_missing_token_fails_locally_without_a_client_call(pane, qtbot, monkeypatch):
    made: list[dict[str, Any]] = []
    _arm(pane, monkeypatch, ("valid", 200, ""), made)
    pane.url_edit.setText("https://demo.borealisdata.ca")
    pane.token_edit.setText("")
    pane._autosave_timer.stop()

    _run_test_connection(pane, qtbot)

    assert made == [], "no client may be built for a missing token"
    assert pane._conn_status.objectName() == "DangerMD"
    assert "API token" in pane._conn_status.text()
    assert "Connected" not in pane._conn_status.text()


def test_unreachable_host_fails_with_a_distinct_message(pane, qtbot, monkeypatch):
    _arm(pane, monkeypatch, ("unreachable", 0, "connection refused"), [])
    pane.url_edit.setText("https://demo.borealisdata.ca")
    pane.token_edit.setText("some-token")
    pane._autosave_timer.stop()

    _run_test_connection(pane, qtbot)

    assert pane._conn_status.objectName() == "DangerMD"
    text = pane._conn_status.text()
    assert "Failed to reach" in text, text
    assert "connection refused" in pane._conn_status.toolTip()
    assert "rejected" not in text.lower()


def test_persist_refuses_the_known_rejected_pair(pane, qtbot, monkeypatch):
    _arm(pane, monkeypatch, ("invalid", 401, ""), [])
    pane.url_edit.setText("https://demo.borealisdata.ca")
    pane.token_edit.setText("bad-token")
    pane._autosave_timer.stop()
    _run_test_connection(pane, qtbot)

    writes: list[dict[str, Any]] = []
    monkeypatch.setattr(pane._config, "save", lambda *a, **k: writes.append(k))
    assert pane.persist() is False
    assert writes == [], "a known-rejected token must not be saved"
    assert pane._config.dataverse.api_token == ""
    assert "rejected" in pane._save_status.text().lower()

    # Editing the token leaves the rejected pair, so saving works again.
    pane.token_edit.setText("different-token")
    pane._autosave_timer.stop()
    assert pane.persist() is True
    assert writes == [{"store_token": True}]
    assert pane._config.dataverse.api_token == "different-token"


class _GatedClient:
    """Worker double: token verdict preset, discovery must stay uncalled."""

    result: ClassVar[tuple[str, int, str]] = ("invalid", 401, "")
    discovered: ClassVar[list[bool]] = []

    def __init__(self, base_url: str, api_token: str) -> None:
        pass

    def check_api_token(self) -> tuple[str, int, str]:
        return self.result

    def list_draft_datasets(self, *args: Any, **kwargs: Any) -> list[Any]:
        self.discovered.append(True)
        return []

    def get_dataset_metadata(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.discovered.append(True)
        return {}

    def user_is_superuser(self) -> None:
        return None

    def get_me(self) -> dict[str, Any]:
        return {}

    def list_curation_states(self) -> None:
        return None


def test_crawl_worker_refuses_to_discover_with_a_rejected_token(qapp, monkeypatch):
    import curation.client as client_module
    from ui.workers import CrawlWorker

    _GatedClient.result = ("invalid", 401, "")
    _GatedClient.discovered = []
    monkeypatch.setattr(client_module, "DataverseClient", _GatedClient)
    worker = CrawlWorker("https://demo.test", "bad-token", "")
    errors: list[str] = []
    finished: list[Any] = []
    worker.error.connect(errors.append)
    worker.finished.connect(finished.append)
    worker.run()
    assert _GatedClient.discovered == [], "discovery ran with a rejected token"
    assert finished == []
    assert errors
    assert "rejected" in errors[0].lower(), errors


def test_crawl_worker_refuses_without_a_token(qapp, monkeypatch):
    import curation.client as client_module
    from ui.workers import CrawlWorker

    _GatedClient.result = ("missing", 0, "")
    _GatedClient.discovered = []
    monkeypatch.setattr(client_module, "DataverseClient", _GatedClient)
    worker = CrawlWorker("https://demo.test", "", "")
    errors: list[str] = []
    worker.error.connect(errors.append)
    worker.run()
    assert _GatedClient.discovered == []
    assert errors
    assert "no dataverse api token" in errors[0].lower(), errors


def test_detail_worker_refuses_with_a_rejected_token(qapp, monkeypatch):
    import curation.client as client_module
    from ui.workers import MetadataWorker

    _GatedClient.result = ("invalid", 403, "")
    _GatedClient.discovered = []
    monkeypatch.setattr(client_module, "DataverseClient", _GatedClient)
    worker = MetadataWorker("https://demo.test", "bad-token", "doi:10.1/X")
    errors: list[str] = []
    finished: list[Any] = []
    worker.error.connect(errors.append)
    worker.finished.connect(lambda *a: finished.append(a))
    worker.run()
    assert _GatedClient.discovered == [], "detail fan-out ran with a rejected token"
    assert finished == []
    assert errors
    assert "rejected" in errors[0].lower(), errors


def test_require_valid_api_token_passes_a_valid_token():
    from ui.workers import _require_valid_api_token

    _GatedClient.result = ("valid", 200, "")
    _require_valid_api_token(_GatedClient("https://demo.test", "tok"))
