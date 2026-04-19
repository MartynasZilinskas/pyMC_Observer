"""Observer identity file (XDG / env / config)."""

from __future__ import annotations

import pytest

from pymc_observer.config import AppConfig, ConfigError, NodeConfig, RadioConfig, ServiceConfig, load_config_dict
from pymc_observer.identity_store import (
    default_identity_path,
    load_or_create_local_identity,
    resolve_identity_path,
)


def test_default_identity_path_respects_xdg_state_home(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    p = default_identity_path()
    assert p == tmp_path / "pymc-observer" / "identity"


def test_load_or_create_stable_pubkey(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv("MC_OBSERVER_IDENTITY", raising=False)
    app = AppConfig(
        node=NodeConfig(),
        radio=RadioConfig(),
        service=ServiceConfig(),
        repeaters=[],
    )
    path = resolve_identity_path(app)
    assert path == default_identity_path()
    id1 = load_or_create_local_identity(path)
    pk1 = id1.get_public_key().hex()
    id2 = load_or_create_local_identity(path)
    assert id2.get_public_key().hex() == pk1
    assert path.is_file()


def test_mc_observer_identity_env_overrides_config_and_default(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    custom = tmp_path / "custom.identity"
    monkeypatch.setenv("MC_OBSERVER_IDENTITY", str(custom))
    app = load_config_dict(
        {
            "node": {"identityPath": str(tmp_path / "ignored.id")},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {},
            "repeaters": [],
        }
    )
    assert resolve_identity_path(app) == custom


def test_invalid_identity_file_length(tmp_path) -> None:
    p = tmp_path / "bad.id"
    p.write_bytes(b"short")
    with pytest.raises(ConfigError, match="32 or 64 bytes"):
        load_or_create_local_identity(p)


def test_resolve_identity_path_from_config_absolute(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MC_OBSERVER_IDENTITY", raising=False)
    abs_id = tmp_path / "cfg.id"
    app = load_config_dict(
        {
            "node": {"identityPath": str(abs_id)},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {},
            "repeaters": [],
        }
    )
    assert resolve_identity_path(app) == abs_id
