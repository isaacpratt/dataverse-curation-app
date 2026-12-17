"""User-saved presets (dv-9a40): base URL + collection, token never on disk."""

from pathlib import Path

import pytest

from curation.config import (
    all_preset_entries,
    load_user_presets,
    save_user_preset,
)


def test_production_preset_is_a_builtin() -> None:
    entries = dict(all_preset_entries())
    assert entries["Borealis \u2014 borealisdata.ca"] == "https://borealisdata.ca"
    assert entries["Borealis Demo \u2014 demo.borealisdata.ca"] == "https://demo.borealisdata.ca"


def test_save_user_preset_roundtrip(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    save_user_preset("My Instance", "https://example.org", collection="dv", path=cfg_path)
    text = cfg_path.read_text(encoding="utf-8")
    # The token is never part of a saved preset.
    assert "MYTOKEN" not in text
    presets = load_user_presets(path=cfg_path)
    assert "My Instance" in presets
    assert presets["My Instance"].base_url == "https://example.org"
    assert presets["My Instance"].collection == "dv"
    # The preset shows up in the combined entry list.
    entries = dict(all_preset_entries(path=cfg_path))
    assert entries["My Instance"] == "https://example.org"


def test_save_user_preset_invalid_url_raises(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    with pytest.raises(ValueError, match="plain HTTP"):
        save_user_preset("Bad", "http://example.org", path=cfg_path)
    assert not cfg_path.exists()


def test_user_preset_survives_config_reload(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.json"
    save_user_preset("My Instance", "https://example.org", collection="dv", path=cfg_path)
    from curation.config import Config

    cfg = Config.load(cfg_path)
    assert cfg.user_presets["My Instance"].base_url == "https://example.org"
    assert "My Instance" in [label for label, _url in all_preset_entries(path=cfg_path)]


class FakeKeyring:
    def __init__(self) -> None:
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str):
        return self.store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self.store.pop((service, username), None)


def test_saved_preset_and_config_never_store_the_token(tmp_path, monkeypatch) -> None:
    """Presets persist URL + collection; the token stays in the keyring."""
    import json

    import curation.config as cfg_module
    from curation.config import KEYRING_SERVICE

    fake = FakeKeyring()
    monkeypatch.setattr(cfg_module, "_keyring", fake)

    cfg_path = tmp_path / "config.json"
    cfg = cfg_module.Config()
    cfg.dataverse.base_url = "https://example.org"
    cfg.dataverse.api_token = "supersecret-token"
    cfg.save(cfg_path)

    save_user_preset("Mine", "https://example.org", collection="dv", path=cfg_path)

    raw_text = cfg_path.read_text(encoding="utf-8")
    assert "supersecret-token" not in raw_text
    data = json.loads(raw_text)
    assert data["presets"]["Mine"] == {"base_url": "https://example.org", "collection": "dv"}
    # The token itself is in the store, keyed by the preset's URL.
    assert fake.store[(KEYRING_SERVICE, "https://example.org")] == "supersecret-token"

    # Reloading keeps both the preset and the keyring-backed token.
    reloaded = cfg_module.Config.load(cfg_path)
    assert reloaded.user_presets["Mine"].base_url == "https://example.org"
    assert reloaded.dataverse.api_token == "supersecret-token"
