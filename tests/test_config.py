"""Config loading and validation."""

from __future__ import annotations

import pytest

from pymc_observer.config import ConfigError, load_config_dict


def test_node_identity_path_parsed():
    app = load_config_dict(
        {
            "node": {"identity_path": "/abs/observer.id"},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {},
            "repeaters": [],
        }
    )
    assert app.node.identity_path == "/abs/observer.id"


def test_node_iata_invalid_length():
    with pytest.raises(ConfigError, match="node.iata"):
        load_config_dict(
            {
                "node": {"iata": "AB"},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {},
                "repeaters": [],
            }
        )


def test_load_example_shape():
    data = {
        "node": {"name": "n1"},
        "radio": {"driver": "sx1262", "profile": "waveshare"},
        "service": {"logLevel": "debug"},
        "repeaters": [
            {
                "enabled": True,
                "alias": "a",
                "publicKey": "ab",
                "path": ["aa", "bb"],
                "credentials": {"guest": "g", "admin": "x"},
            }
        ],
    }
    app = load_config_dict(data)
    assert app.node.name == "n1"
    assert app.radio.profile == "waveshare"
    assert app.service.log_level == "DEBUG"
    assert len(app.repeaters) == 1
    assert app.repeaters[0].path == ["AA", "BB"]
    assert app.repeaters[0].credentials.guest == "g"
    assert app.repeaters[0].credentials.login_password() == "g"
    assert app.repeaters[0].credentials.login_password_source() == "guest"


def test_login_password_explicit_password_overrides_guest_admin():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {},
            "repeaters": [
                {
                    "alias": "a",
                    "publicKey": "ab",
                    "credentials": {
                        "password": "from-password-key",
                        "guest": "g",
                        "admin": "adm",
                    },
                }
            ],
        }
    )
    c = app.repeaters[0].credentials
    assert c.login_password() == "from-password-key"
    assert c.login_password_source() == "password"


def test_login_password_guest_before_admin_when_no_password_key():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {},
            "repeaters": [
                {
                    "alias": "a",
                    "publicKey": "ab",
                    "credentials": {"guest": "", "admin": "adm"},
                }
            ],
        }
    )
    c = app.repeaters[0].credentials
    assert c.login_password() == ""
    assert c.login_password_source() == "guest"


def test_login_password_admin_fallback():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {},
            "repeaters": [
                {
                    "alias": "a",
                    "publicKey": "ab",
                    "credentials": {"admin": "secret"},
                }
            ],
        }
    )
    c = app.repeaters[0].credentials
    assert c.login_password() == "secret"
    assert c.login_password_source() == "admin"


def test_login_password_default_empty():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {},
            "repeaters": [{"alias": "a", "publicKey": "ab", "credentials": {}}],
        }
    )
    c = app.repeaters[0].credentials
    assert c.login_password() == ""
    assert c.login_password_source() == "default"


def test_login_password_explicit_empty_string():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {},
            "repeaters": [
                {
                    "alias": "a",
                    "publicKey": "ab",
                    "credentials": {"password": "", "guest": "ignored"},
                }
            ],
        }
    )
    c = app.repeaters[0].credentials
    assert c.login_password() == ""
    assert c.login_password_source() == "password"


def test_duplicate_alias_rejected():
    data = {
        "node": {},
        "radio": {"driver": "sx1262", "profile": "waveshare"},
        "service": {},
        "repeaters": [
            {"alias": "x", "publicKey": "a"},
            {"alias": "x", "publicKey": "b"},
        ],
    }
    with pytest.raises(ConfigError, match="duplicate"):
        load_config_dict(data)


def test_path_hop_invalid():
    data = {
        "node": {},
        "radio": {"driver": "sx1262", "profile": "waveshare"},
        "service": {},
        "repeaters": [{"alias": "x", "publicKey": "ab", "path": ["1"]}],
    }
    with pytest.raises(ConfigError, match="path\\[0\\]"):
        load_config_dict(data)


def test_unsupported_driver():
    data = {
        "node": {},
        "radio": {"driver": "kiss", "profile": "waveshare"},
        "service": {},
        "repeaters": [],
    }
    with pytest.raises(ConfigError, match="unsupported radio.driver"):
        load_config_dict(data)


def test_mesh_node_config_subset():
    from pymc_observer.config import mesh_node_config_dict

    app = load_config_dict(
        {
            "node": {"name": "obs"},
            "radio": {"driver": "sx1262", "profile": "uconsole", "frequency": 868000000},
            "service": {},
            "repeaters": [],
        }
    )
    d = mesh_node_config_dict(app)
    assert d["node"]["name"] == "obs"
    assert d["radio"]["profile"] == "uconsole"
    assert d["radio"]["frequency"] == 868000000


def test_radio_mhz_khz_and_coding_rate():
    app = load_config_dict(
        {
            "node": {},
            "radio": {
                "driver": "sx1262",
                "profile": "waveshare",
                "frequency_mhz": 869.618,
                "bandwidth_khz": 62.5,
                "spreading_factor": 8,
                "coding_rate": 8,
            },
            "service": {},
            "repeaters": [],
        }
    )
    assert app.radio.frequency == 869_618_000
    assert app.radio.bandwidth == 62_500
    assert app.radio.spreading_factor == 8
    assert app.radio.coding_rate == 8


def test_frequency_hz_and_mhz_must_agree():
    with pytest.raises(ConfigError, match="do not match"):
        load_config_dict(
            {
                "node": {},
                "radio": {
                    "driver": "sx1262",
                    "profile": "waveshare",
                    "frequency": 869_618_000,
                    "frequency_mhz": 869.0,
                },
                "service": {},
                "repeaters": [],
            }
        )


def test_coding_rate_out_of_range():
    with pytest.raises(ConfigError, match="coding_rate"):
        load_config_dict(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare", "coding_rate": 9},
                "service": {},
                "repeaters": [],
            }
        )
