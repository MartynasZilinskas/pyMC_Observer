"""service.modules JSON parsing."""

from __future__ import annotations

import pytest

from pymc_core.protocol.utils import PAYLOAD_TYPES

from pymc_observer.config import (
    ConfigError,
    LetsmeshModuleConfig,
    LoggingModuleConfig,
    RepeaterTelemetryMqttModuleConfig,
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


def test_letsmesh_custom_brokers():
    app = load_config_dict(
        {
            "node": {"iata": "lax"},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {
                "modules": [
                    {
                        "type": "letsmesh",
                        "enabled": True,
                        "brokers": [
                            {"host": "mqtt-eu-v1.letsmesh.net", "port": 443},
                        ],
                    }
                ]
            },
            "repeaters": [],
        }
    )
    m = app.service.modules[0]
    assert isinstance(m, LetsmeshModuleConfig)
    assert len(m.brokers) == 1
    assert m.brokers[0].host == "mqtt-eu-v1.letsmesh.net"
    assert m.brokers[0].port == 443
    assert m.brokers[0].audience == "mqtt-eu-v1.letsmesh.net"


def test_letsmesh_owner_public_key_must_be_64_hex():
    with pytest.raises(ConfigError, match="64 hexadecimal"):
        load_config_dict(
            {
                "node": {"iata": "lax"},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {
                    "modules": [
                        {"type": "letsmesh", "enabled": True, "owner": "not64hex"},
                    ]
                },
                "repeaters": [],
            }
        )


def test_letsmesh_owner_email_requires_at_sign():
    with pytest.raises(ConfigError, match="email address"):
        load_config_dict(
            {
                "node": {"iata": "lax"},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {
                    "modules": [
                        {"type": "letsmesh", "enabled": True, "email": "not-an-email"},
                    ]
                },
                "repeaters": [],
            }
        )


def test_letsmesh_brokers_empty_rejected():
    with pytest.raises(ConfigError, match="at least one broker"):
        load_config_dict(
            {
                "node": {"iata": "lax"},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {
                    "modules": [
                        {"type": "letsmesh", "enabled": True, "brokers": []},
                    ]
                },
                "repeaters": [],
            }
        )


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


def test_letsmesh_firmware_version_optional():
    app = load_config_dict(
        {
            "node": {"iata": "lax"},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {
                "modules": [
                    {
                        "type": "letsmesh",
                        "enabled": True,
                        "firmwareVersion": "2.4.1",
                    }
                ]
            },
            "repeaters": [],
        }
    )
    m = app.service.modules[0]
    assert isinstance(m, LetsmeshModuleConfig)
    assert m.firmware_version == "2.4.1"


def test_letsmesh_status_interval_model_disallowed_types():
    app = load_config_dict(
        {
            "node": {"iata": "lax"},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {
                "modules": [
                    {
                        "type": "letsmesh",
                        "enabled": True,
                        "statusInterval": 120,
                        "model": "CustomObserver",
                        "disallowedPacketTypes": ["ADVERT", "REQ", "not_a_real_type"],
                    }
                ]
            },
            "repeaters": [],
        }
    )
    m = app.service.modules[0]
    assert isinstance(m, LetsmeshModuleConfig)
    assert m.status_interval == 120
    assert m.model == "CustomObserver"
    name_to_code = {name.upper(): code for code, name in PAYLOAD_TYPES.items()}
    assert name_to_code["ADVERT"] in m.disallowed_packet_type_codes
    assert name_to_code["REQ"] in m.disallowed_packet_type_codes


def test_letsmesh_disallowed_packet_types_must_be_strings():
    with pytest.raises(ConfigError, match="disallowedPacketTypes"):
        load_config_dict(
            {
                "node": {"iata": "lax"},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {
                    "modules": [
                        {
                            "type": "letsmesh",
                            "enabled": True,
                            "disallowedPacketTypes": [1],
                        }
                    ]
                },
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


def _sample_repeater():
    return [
        {
            "enabled": True,
            "alias": "r1",
            "publicKey": "aa" * 32,
            "credentials": {"guest": "pw"},
        }
    ]


def test_repeater_telemetry_mqtt_parse():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {
                "modules": [
                    {
                        "type": "repeater_telemetry_mqtt",
                        "enabled": True,
                        "host": "mqtt.example",
                        "port": 1883,
                        "username": "u",
                        "password": "p",
                        "cron": "*/15 * * * *",
                        "jitterMaxSec": 2.5,
                        "runOnStart": False,
                        "homeAssistantDiscovery": True,
                        "homeAssistantDiscoveryPrefix": "ha",
                    }
                ]
            },
            "repeaters": _sample_repeater(),
        }
    )
    m = app.service.modules[0]
    assert isinstance(m, RepeaterTelemetryMqttModuleConfig)
    assert m.host == "mqtt.example"
    assert m.cron == "*/15 * * * *"
    assert m.jitter_max_sec == 2.5
    assert m.run_on_start is False
    assert m.home_assistant_discovery is True
    assert m.home_assistant_discovery_prefix == "ha"


def test_repeater_telemetry_mqtt_invalid_cron():
    with pytest.raises(ConfigError, match="invalid cron"):
        load_config_dict(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {
                    "modules": [
                        {
                            "type": "repeater_telemetry_mqtt",
                            "enabled": True,
                            "host": "h",
                            "port": 1883,
                            "cron": "not-a-cron",
                        }
                    ]
                },
                "repeaters": _sample_repeater(),
            }
        )


def test_repeater_telemetry_mqtt_unknown_timezone():
    with pytest.raises(ConfigError, match="unknown timezone"):
        load_config_dict(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {
                    "modules": [
                        {
                            "type": "repeater_telemetry_mqtt",
                            "enabled": True,
                            "host": "h",
                            "port": 1883,
                            "cron": "0 * * * *",
                            "timezone": "NoSuch/Zone_ever",
                        }
                    ]
                },
                "repeaters": _sample_repeater(),
            }
        )


def test_repeater_telemetry_mqtt_enabled_requires_host():
    with pytest.raises(ConfigError, match="host is required"):
        load_config_dict(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {
                    "modules": [
                        {
                            "type": "repeater_telemetry_mqtt",
                            "enabled": True,
                            "port": 1883,
                            "cron": "0 * * * *",
                        }
                    ]
                },
                "repeaters": _sample_repeater(),
            }
        )


def test_repeater_telemetry_mqtt_enabled_requires_repeater():
    with pytest.raises(ConfigError, match="At least one enabled repeater"):
        load_config_dict(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {
                    "modules": [
                        {
                            "type": "repeater_telemetry_mqtt",
                            "enabled": True,
                            "host": "h",
                            "port": 1883,
                            "cron": "0 * * * *",
                        }
                    ]
                },
                "repeaters": [],
            }
        )


def test_repeater_telemetry_mqtt_disabled_skips_cron_validation():
    app = load_config_dict(
        {
            "node": {},
            "radio": {"driver": "sx1262", "profile": "waveshare"},
            "service": {
                "modules": [
                    {
                        "type": "repeater_telemetry_mqtt",
                        "enabled": False,
                        "host": "",
                        "cron": "",
                    }
                ]
            },
            "repeaters": [],
        }
    )
    assert isinstance(app.service.modules[0], RepeaterTelemetryMqttModuleConfig)
    assert app.service.modules[0].enabled is False


def test_repeater_telemetry_mqtt_empty_discovery_prefix_rejected():
    with pytest.raises(ConfigError, match="homeAssistantDiscoveryPrefix"):
        load_config_dict(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {
                    "modules": [
                        {
                            "type": "repeater_telemetry_mqtt",
                            "enabled": True,
                            "host": "h",
                            "port": 1883,
                            "cron": "0 * * * *",
                            "homeAssistantDiscovery": True,
                            "homeAssistantDiscoveryPrefix": "",
                        }
                    ]
                },
                "repeaters": _sample_repeater(),
            }
        )
