"""The support bundle: live at click time, shaped for a support request.

Covers dv-9a40 item (a): the bundle carries the app version, the paths
(in ~ shorthand), the identity rows and the log tail - and never the API
token, not even when the log captured a line containing it.
"""

from pathlib import Path

import pytest

import curation.applog as applog
from curation.config import Config
from ui import support_bundle


@pytest.fixture(autouse=True)
def _clean_log():
    applog.clear()
    yield
    applog.clear()


def _config(tmp_path: Path) -> Config:
    cfg = Config()
    cfg.app.workspace = Path.home() / "Documents" / "curation-workspace"
    cfg.dataverse.base_url = "https://example.org"
    cfg.dataverse.collection = "dv"
    cfg.dataverse.api_token = "supersecret-token-123"
    cfg.source_path = Path(tmp_path) / "config.json"
    cfg.source_path.write_text("{}", encoding="utf-8")
    return cfg


def test_bundle_contains_version_paths_identity_and_token_free(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    monkeypatch.setattr(support_bundle, "_provenance", lambda: ("abc1234", "deadbeef42"))
    identity = {
        "identifier": "curator1",
        "name": "Ada Curator",
        "superuser": "no",
        "affiliation": "Example U",
        "role": "curator",
    }
    text = support_bundle.build_support_bundle(cfg, identity=identity)

    from engine import __version__

    assert f"version: {__version__}" in text
    # Paths are ~-shorthand, never the raw home directory.
    assert "~" in text
    assert str(Path.home()) not in text
    assert "curator1" in text
    assert "Ada Curator" in text
    assert "https://example.org" in text
    assert "dv" in text
    assert "abc1234" in text
    # The token never appears - value or otherwise.
    assert "supersecret-token-123" not in text


def test_bundle_scrubs_a_token_that_reached_the_log(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    monkeypatch.setattr(support_bundle, "_provenance", lambda: ("abc1234", "deadbeef42"))
    applog.log("GET https://example.org/api?key=supersecret-token-123 200")
    text = support_bundle.build_support_bundle(cfg, identity=None)
    assert "supersecret-token-123" not in text


def test_bundle_scrubs_the_env_token(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    monkeypatch.setattr(support_bundle, "_provenance", lambda: ("abc1234", "deadbeef42"))
    monkeypatch.setenv("DATAVERSE_API_TOKEN", "env-token-xyz")
    applog.log("request carried env-token-xyz in plain sight")
    text = support_bundle.build_support_bundle(cfg, identity=None)
    assert "env-token-xyz" not in text


def test_bundle_includes_the_recent_log_tail(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    monkeypatch.setattr(support_bundle, "_provenance", lambda: ("abc1234", "deadbeef42"))
    applog.log("a-very-distinctive-marker-line")
    text = support_bundle.build_support_bundle(cfg, identity=None)
    assert "recent log (" in text
    assert "a-very-distinctive-marker-line" in text


def test_tilde_path_uses_home_shorthand(tmp_path, monkeypatch):
    import os

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    assert support_bundle.tilde_path(home / "Documents" / "ws") == os.sep.join(
        ["~", "Documents", "ws"]
    ).replace("/", os.sep)
    assert support_bundle.tilde_path(home) == "~"
    outside = tmp_path / "elsewhere"
    assert support_bundle.tilde_path(outside) == str(outside)
