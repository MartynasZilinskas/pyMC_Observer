"""service.modules JSON parsing."""

from __future__ import annotations

import pytest

from pymc_observer.config import (
    ConfigError,
    LetsmeshModuleConfig,
    LoggingModuleConfig,
    load_config_dict,
)


def test_default_logging_when_modules_omitted():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {"logLevel": "INFO"},
            "repeaters": [],
        }
    )
    assert len(app.service.modules) == 1
    assert isinstance(app.service.modules[0], LoggingModuleConfig)
    assert app.service.modules[0].enabled is True


def test_explicit_empty_modules():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {"modules": []},
            "repeaters": [],
        }
    )
    assert app.service.modules == []


def test_logging_and_letsmesh_modules():
    app = load_config_dict(
        {
            "node": {"name": "n1", "iata": "lax"},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {
                "modules": [
                    {"type": "logging", "enabled": True},
                    {"type": "letsmesh", "enabled": True, "keepalive": 120},
                ]
            },
            "repeaters": [],
        }
    )
    assert len(app.service.modules) == 2
    assert isinstance(app.service.modules[0], LoggingModuleConfig)
    m = app.service.modules[1]
    assert isinstance(m, LetsmeshModuleConfig)
    assert m.enabled is True
    assert m.keepalive == 120
    assert app.node.iata == "LAX"


def test_letsmesh_enabled_requires_iata():
    with pytest.raises(ConfigError, match="node.iata"):
        load_config_dict(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {"modules": [{"type": "letsmesh", "enabled": True}]},
                "repeaters": [],
            }
        )


def test_letsmesh_disabled_allows_missing_iata():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {"modules": [{"type": "letsmesh", "enabled": False}]},
            "repeaters": [],
        }
    )
    assert isinstance(app.service.modules[0], LetsmeshModuleConfig)


def test_unknown_module_type():
    with pytest.raises(ConfigError, match="type must be"):
        load_config_dict(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {"modules": [{"type": "nope"}]},
                "repeaters": [],
            }
        )
