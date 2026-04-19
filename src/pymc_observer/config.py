"""Load and validate JSON configuration."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pymc_core.protocol.utils import PAYLOAD_TYPES

_HOP_RE = re.compile(r"^[0-9A-Fa-f]{2}$")
_IATA_RE = re.compile(r"^[A-Z]{3}$")
# Ed25519 public key hex (32 bytes) for optional LetsMesh JWT ``owner`` claim
_OWNER_PUBKEY_HEX64_RE = re.compile(r"^[0-9A-Fa-f]{64}$")


@dataclass
class LoggingModuleConfig:
    """Log observed packets (``OBS`` lines) to the configured logger."""

    enabled: bool = True


@dataclass(frozen=True)
class LetsmeshBrokerConfig:
    """One LetsMesh MQTT broker (WebSocket TLS + JWT password)."""

    host: str
    port: int
    audience: str  # JWT ``aud`` claim (often same as hostname)


DEFAULT_LETSMESH_BROKERS: tuple[LetsmeshBrokerConfig, ...] = (
    LetsmeshBrokerConfig("mqtt-us-v1.letsmesh.net", 443, "mqtt-us-v1.letsmesh.net"),
    LetsmeshBrokerConfig("mqtt-eu-v1.letsmesh.net", 443, "mqtt-eu-v1.letsmesh.net"),
)


@dataclass
class LetsmeshModuleConfig:
    """Publish to LetsMesh MQTT brokers (requires ``mqtt`` extra; default is US+EU LetsMesh.net)."""

    enabled: bool = True
    qos: int = 0
    queue_max: int = 1000
    reconnect_min_sec: float = 1.0
    reconnect_max_sec: float = 60.0
    keepalive: int = 120
    client_id: str | None = None
    jwt_ttl_sec: float = 3600.0
    brokers: tuple[LetsmeshBrokerConfig, ...] = DEFAULT_LETSMESH_BROKERS
    # Optional MeshCore MQTT JWT claims (LetsMesh / meshcore-ha convention)
    owner_public_key: str | None = None  # 64 hex chars → payload key ``owner``
    owner_email: str | None = None  # contact → payload key ``email``
    # Repeater-aligned LetsMesh behaviour
    status_interval: int = 300  # seconds; 0 disables periodic status (initial online still sent)
    model: str = "pyMC-Observer"
    # LetsMesh status ``firmware_version`` (optional; see README — map UIs expect MeshCore-like labels)
    firmware_version: str | None = None
    disallowed_packet_type_codes: frozenset[int] = field(default_factory=frozenset)


@dataclass
class RepeaterTelemetryMqttModuleConfig:
    """Poll configured repeaters on a cron schedule and publish status over TCP MQTT."""

    enabled: bool = True
    host: str = ""
    port: int = 1883
    username: str = ""
    password: str = ""
    qos: int = 0
    keepalive: int = 120
    client_id: str | None = None
    use_tls: bool = False
    reconnect_min_sec: float = 1.0
    reconnect_max_sec: float = 60.0
    cron: str = ""
    timezone: str | None = None  # IANA name; None = UTC
    jitter_max_sec: float = 0.0
    run_on_start: bool = True
    home_assistant_discovery: bool = False
    home_assistant_discovery_prefix: str = "homeassistant"


ServiceModuleConfig = LoggingModuleConfig | LetsmeshModuleConfig | RepeaterTelemetryMqttModuleConfig


@dataclass
class NodeConfig:
    name: str = "observer-node"
    iata: str | None = None  # three-letter code (e.g. LAX) for LetsMesh topic paths
    identity_path: str | None = None  # optional path to Ed25519 seed file (see identity_store)


@dataclass
class RadioConfig:
    driver: str = "sx1262"
    profile: str = "waveshare"
    frequency: int | None = None
    tx_power: int | None = None
    spreading_factor: int | None = None
    bandwidth: int | None = None
    coding_rate: int | None = None
    preamble_length: int | None = None
    # Optional pin / bus overrides (None = use profile defaults)
    bus_id: int | None = None
    cs_id: int | None = None
    cs_pin: int | None = None
    reset_pin: int | None = None
    busy_pin: int | None = None
    irq_pin: int | None = None
    txen_pin: int | None = None
    rxen_pin: int | None = None
    is_waveshare: bool | None = None


@dataclass
class ServiceConfig:
    log_level: str = "INFO"
    modules: list[ServiceModuleConfig] = field(default_factory=list)


@dataclass
class RepeaterCredentials:
    """Wire password for MeshCore repeater login (one string per attempt; may be empty).

    JSON precedence for :meth:`login_password`:

    1. If the ``password`` key is present, its value (after normalisation) is always sent,
       including empty string (blank login / ACL-only behaviour on the repeater).
    2. Else if the ``guest`` key is present, that value is sent (may be empty).
    3. Else if the ``admin`` key is present, that value is sent.
    4. Else send ``""``.

    Legacy configs often set only ``guest`` / ``admin``; those continue to work.
    """

    explicit_password: str | None = None
    guest: str = ""
    admin: str = ""
    guest_key_present: bool = False
    admin_key_present: bool = False

    def login_password(self) -> str:
        if self.explicit_password is not None:
            return self.explicit_password
        if self.guest_key_present:
            return self.guest
        if self.admin_key_present:
            return self.admin
        return ""

    def login_password_source(self) -> str:
        """Where :meth:`login_password` comes from (for display)."""
        if self.explicit_password is not None:
            return "password"
        if self.guest_key_present:
            return "guest"
        if self.admin_key_present:
            return "admin"
        return "default"


@dataclass
class RepeaterConfig:
    enabled: bool
    alias: str
    public_key: str
    path: list[str] = field(default_factory=list)
    credentials: RepeaterCredentials = field(default_factory=RepeaterCredentials)


@dataclass
class AppConfig:
    node: NodeConfig
    radio: RadioConfig
    service: ServiceConfig
    repeaters: list[RepeaterConfig]


class ConfigError(ValueError):
    """Invalid configuration file or contents."""


def _require_mapping(data: Any, what: str) -> Mapping[str, Any]:
    if not isinstance(data, Mapping):
        raise ConfigError(f"{what} must be a JSON object")
    return data


def _parse_credentials(raw: Any) -> RepeaterCredentials:
    if raw is None:
        return RepeaterCredentials()
    m = _require_mapping(raw, "credentials")

    def _norm_value(key: str) -> tuple[str, bool]:
        if key not in m:
            return "", False
        v = m.get(key)
        s = "" if v is None else str(v).strip()
        return s, True

    guest, guest_key_present = _norm_value("guest")
    admin, admin_key_present = _norm_value("admin")

    if "password" in m:
        pv = m.get("password")
        wire_from_password_key: str | None = "" if pv is None else str(pv).strip()
    else:
        wire_from_password_key = None

    return RepeaterCredentials(
        explicit_password=wire_from_password_key,
        guest=guest,
        admin=admin,
        guest_key_present=guest_key_present,
        admin_key_present=admin_key_present,
    )


def _parse_path(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError("path must be a JSON array of 2-digit hex hop ids")
    hops: list[str] = []
    for i, item in enumerate(raw):
        s = str(item).strip()
        if not _HOP_RE.match(s):
            raise ConfigError(f"path[{i}] must be a 2-digit hex string, got {item!r}")
        hops.append(s.upper())
    return hops


def _parse_repeaters(raw: Any) -> list[RepeaterConfig]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError("repeaters must be a JSON array")
    seen_aliases: set[str] = set()
    out: list[RepeaterConfig] = []
    for i, item in enumerate(raw):
        m = _require_mapping(item, f"repeaters[{i}]")
        alias = str(m.get("alias", "")).strip()
        if not alias:
            raise ConfigError(f"repeaters[{i}].alias is required")
        if alias in seen_aliases:
            raise ConfigError(f"duplicate repeater alias: {alias!r}")
        seen_aliases.add(alias)
        pk = str(m.get("publicKey", "")).strip()
        if not pk:
            raise ConfigError(f"repeaters[{i}].publicKey is required")
        out.append(
            RepeaterConfig(
                enabled=bool(m.get("enabled", True)),
                alias=alias,
                public_key=pk,
                path=_parse_path(m.get("path")),
                credentials=_parse_credentials(m.get("credentials")),
            )
        )
    return out


def _opt_number(m: Mapping[str, Any], key: str) -> float | None:
    v = m.get(key)
    if v is None:
        return None
    if isinstance(v, bool):
        raise ConfigError(f"radio.{key} must be a number, not bool")
    if isinstance(v, (int, float)):
        return float(v)
    raise ConfigError(f"radio.{key} must be a number")


def _resolve_frequency_hz(m: Mapping[str, Any]) -> int | None:
    """``frequency`` (Hz) and/or ``frequency_mhz`` (MHz); both may not disagree."""
    hz_key = "frequency"
    mhz_key = "frequency_mhz"
    v_hz = m.get(hz_key)
    v_mhz = _opt_number(m, mhz_key)

    freq_int: int | None = None
    if v_hz is not None:
        if isinstance(v_hz, bool) or not isinstance(v_hz, int):
            raise ConfigError(f"radio.{hz_key} must be an integer (Hz)")
        freq_int = int(v_hz)
    if v_mhz is not None:
        from_mhz = int(round(v_mhz * 1_000_000))
        if freq_int is not None and from_mhz != freq_int:
            raise ConfigError(
                f"radio.{hz_key} ({freq_int}) and radio.{mhz_key} ({v_mhz}) do not match"
            )
        freq_int = from_mhz
    return freq_int


def _resolve_bandwidth_hz(m: Mapping[str, Any]) -> int | None:
    """``bandwidth`` (Hz) and/or ``bandwidth_khz`` (kHz); both may not disagree."""
    hz_key = "bandwidth"
    khz_key = "bandwidth_khz"
    v_hz = m.get(hz_key)
    v_khz = _opt_number(m, khz_key)

    bw: int | None = None
    if v_hz is not None:
        if isinstance(v_hz, bool) or not isinstance(v_hz, int):
            raise ConfigError(f"radio.{hz_key} must be an integer (Hz)")
        bw = int(v_hz)
    if v_khz is not None:
        from_khz = int(round(v_khz * 1000.0))
        if bw is not None and from_khz != bw:
            raise ConfigError(
                f"radio.{hz_key} ({bw}) and radio.{khz_key} ({v_khz}) do not match"
            )
        bw = from_khz
    return bw


def _normalize_coding_rate(raw: Any) -> int | None:
    """LoRa coding rate for pyMC_Core / SX126x: denominator **4–8** (4/4 … 4/8); use **8** for 4/8."""
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ConfigError(
            "radio.coding_rate must be an integer 4–8 "
            "(LoRa denominator: 5=4/5, 6=4/6, 7=4/7, 8=4/8; 4=4/4)"
        )
    if 4 <= raw <= 8:
        return raw
    raise ConfigError(
        "radio.coding_rate must be between 4 and 8 inclusive "
        "(e.g. 8 for coding rate 4/8)"
    )


def _parse_radio(raw: Any) -> RadioConfig:
    m = _require_mapping(raw, "radio") if raw is not None else {}
    driver = str(m.get("driver", "sx1262")).lower()
    if driver != "sx1262":
        raise ConfigError(f"unsupported radio.driver: {driver!r} (only sx1262)")
    profile = str(m.get("profile", "waveshare")).lower()
    allowed = {"waveshare", "uconsole", "meshadv-mini"}
    if profile not in allowed:
        raise ConfigError(f"unsupported radio.profile: {profile!r}; expected one of {sorted(allowed)}")

    def opt_int(key: str) -> int | None:
        v = m.get(key)
        if v is None:
            return None
        if isinstance(v, bool):
            raise ConfigError(f"radio.{key} must be an integer, not bool")
        if isinstance(v, int):
            return v
        raise ConfigError(f"radio.{key} must be an integer")

    is_wav = m.get("is_waveshare")
    if is_wav is not None and not isinstance(is_wav, bool):
        raise ConfigError("radio.is_waveshare must be a boolean if set")

    return RadioConfig(
        driver=driver,
        profile=profile,
        frequency=_resolve_frequency_hz(m),
        tx_power=opt_int("tx_power"),
        spreading_factor=opt_int("spreading_factor"),
        bandwidth=_resolve_bandwidth_hz(m),
        coding_rate=_normalize_coding_rate(m.get("coding_rate")),
        preamble_length=opt_int("preamble_length"),
        bus_id=opt_int("bus_id"),
        cs_id=opt_int("cs_id"),
        cs_pin=opt_int("cs_pin"),
        reset_pin=opt_int("reset_pin"),
        busy_pin=opt_int("busy_pin"),
        irq_pin=opt_int("irq_pin"),
        txen_pin=opt_int("txen_pin"),
        rxen_pin=opt_int("rxen_pin"),
        is_waveshare=is_wav if isinstance(is_wav, bool) else None,
    )


def _parse_node(raw: Any) -> NodeConfig:
    m = _require_mapping(raw, "node") if raw is not None else {}
    name = str(m.get("name", "observer-node")).strip() or "observer-node"
    raw_iata = m.get("iata")
    if raw_iata is None or (isinstance(raw_iata, str) and not str(raw_iata).strip()):
        iata: str | None = None
    else:
        iata = str(raw_iata).strip().upper()
        if not _IATA_RE.match(iata):
            raise ConfigError("node.iata must be exactly three letters A–Z (e.g. LAX)")
    id_raw = m.get("identityPath", m.get("identity_path"))
    if id_raw is None or (isinstance(id_raw, str) and not str(id_raw).strip()):
        identity_path: str | None = None
    else:
        identity_path = str(id_raw).strip()
    return NodeConfig(name=name, iata=iata, identity_path=identity_path)


def _mqtt_first_str(m: Mapping[str, Any], keys: tuple[str, ...]) -> str:
    for k in keys:
        if k in m and m[k] is not None:
            s = str(m[k]).strip()
            if s:
                return s
    return ""


def _mqtt_opt_str(m: Mapping[str, Any], keys: tuple[str, ...]) -> str | None:
    s = _mqtt_first_str(m, keys)
    return s or None


def _mqtt_int_field(m: Mapping[str, Any], key: str, *, default: int, where: str) -> int:
    if key not in m or m[key] is None:
        return default
    v = m[key]
    if isinstance(v, bool):
        raise ConfigError(f"{where}: {key} must be an integer, not bool")
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    raise ConfigError(f"{where}: {key} must be an integer")


def _parse_modules_list(raw: Any, where: str) -> list[ServiceModuleConfig]:
    if not isinstance(raw, list):
        raise ConfigError(f"{where} must be a JSON array")
    if len(raw) == 0:
        return []
    out: list[ServiceModuleConfig] = []
    for i, item in enumerate(raw):
        mm = _require_mapping(item, f"{where}[{i}]")
        t = str(mm.get("type", "")).strip().lower()
        if t == "logging":
            out.append(LoggingModuleConfig(enabled=bool(mm.get("enabled", True))))
        elif t == "letsmesh":
            out.append(_parse_letsmesh_module(mm, f"{where}[{i}]"))
        elif t == "repeater_telemetry_mqtt":
            out.append(_parse_repeater_telemetry_mqtt_module(mm, f"{where}[{i}]"))
        else:
            raise ConfigError(
                f"{where}[{i}].type must be 'logging', 'letsmesh', or 'repeater_telemetry_mqtt', got {t!r}"
            )
    return out


def _parse_disallowed_packet_types(raw: Any, where: str) -> frozenset[int]:
    """Map payload type names (``REQ``, ``ADVERT``, …) to wire codes; unknown names ignored."""
    if raw is None:
        return frozenset()
    if not isinstance(raw, list):
        raise ConfigError(f"{where}.disallowedPacketTypes must be a JSON array")
    type_name_map = {name.upper(): code for code, name in PAYLOAD_TYPES.items()}
    out: set[int] = set()
    for i, item in enumerate(raw):
        if not isinstance(item, str):
            raise ConfigError(f"{where}.disallowedPacketTypes[{i}] must be a string")
        name = item.strip().upper()
        if not name:
            continue
        code = type_name_map.get(name)
        if code is not None:
            out.add(code)
    return frozenset(out)


def _parse_letsmesh_brokers(raw: Any, where: str) -> tuple[LetsmeshBrokerConfig, ...]:
    """Parse ``brokers`` array; omit key to keep :data:`DEFAULT_LETSMESH_BROKERS`."""
    if raw is None:
        return DEFAULT_LETSMESH_BROKERS
    if not isinstance(raw, list):
        raise ConfigError(f"{where}.brokers must be a JSON array")
    if len(raw) == 0:
        raise ConfigError(f"{where}.brokers must contain at least one broker")
    if len(raw) > 8:
        raise ConfigError(f"{where}.brokers supports at most 8 entries")
    out: list[LetsmeshBrokerConfig] = []
    for i, item in enumerate(raw):
        bm = _require_mapping(item, f"{where}.brokers[{i}]")
        host = str(bm.get("host", "")).strip()
        if not host:
            raise ConfigError(f"{where}.brokers[{i}].host is required")
        port = _mqtt_int_field(bm, "port", default=443, where=f"{where}.brokers[{i}]")
        if not (1 <= port <= 65535):
            raise ConfigError(f"{where}.brokers[{i}].port must be between 1 and 65535")
        aud = _mqtt_first_str(bm, ("audience", "jwtAudience", "jwt_audience"))
        if not aud:
            aud = host
        out.append(LetsmeshBrokerConfig(host=host, port=port, audience=aud))
    return tuple(out)


def _parse_letsmesh_module(m: Mapping[str, Any], where: str) -> LetsmeshModuleConfig:
    enabled = bool(m.get("enabled", True))
    qos = _mqtt_int_field(m, "qos", default=0, where=where)
    if qos not in (0, 1, 2):
        raise ConfigError(f"{where}: qos must be 0, 1, or 2")
    if "queue_max" in m and m["queue_max"] is not None:
        queue_max = _mqtt_int_field(m, "queue_max", default=1000, where=where)
    else:
        queue_max = _mqtt_int_field(m, "queueMax", default=1000, where=where)
    if queue_max < 1:
        raise ConfigError(f"{where}: queueMax must be >= 1")
    rmin = float(m.get("reconnectMinSec", m.get("reconnect_min_sec", 1.0)))
    rmax = float(m.get("reconnectMaxSec", m.get("reconnect_max_sec", 60.0)))
    if rmin <= 0 or rmax <= 0 or rmin > rmax:
        raise ConfigError(f"{where}: reconnectMinSec/reconnectMaxSec must be positive and min <= max")
    keepalive = _mqtt_int_field(m, "keepalive", default=120, where=where)
    if keepalive < 5:
        raise ConfigError(f"{where}: keepalive must be >= 5")
    client_id = _mqtt_opt_str(m, ("clientId", "client_id"))
    jwt_ttl = float(m.get("jwtTtlSec", m.get("jwt_ttl_sec", 3600.0)))
    if jwt_ttl < 60:
        raise ConfigError(f"{where}: jwtTtlSec must be >= 60")
    brokers = _parse_letsmesh_brokers(m.get("brokers"), where)
    owner_raw = _mqtt_first_str(m, ("ownerPublicKey", "owner_public_key", "owner"))
    owner_public_key: str | None = None
    if owner_raw:
        o = owner_raw.strip()
        if not _OWNER_PUBKEY_HEX64_RE.match(o):
            raise ConfigError(
                f"{where}: owner / ownerPublicKey must be exactly 64 hexadecimal characters (Ed25519 public key)"
            )
        owner_public_key = o.upper()
    owner_email_raw = _mqtt_first_str(m, ("ownerEmail", "owner_email", "email"))
    owner_email: str | None = None
    if owner_email_raw:
        if "@" not in owner_email_raw:
            raise ConfigError(f"{where}: ownerEmail / email must look like an email address")
        owner_email = owner_email_raw
    _raw_si = m.get("statusInterval", m.get("status_interval", 300))
    if _raw_si is None:
        status_interval = 300
    elif isinstance(_raw_si, bool):
        raise ConfigError(f"{where}: statusInterval must be an integer, not bool")
    elif isinstance(_raw_si, (int, float)):
        status_interval = int(_raw_si)
    else:
        raise ConfigError(f"{where}: statusInterval must be an integer")
    if status_interval < 0:
        raise ConfigError(f"{where}: statusInterval must be >= 0")
    model_raw = _mqtt_opt_str(m, ("model",))
    model = (model_raw.strip() if model_raw else "") or "pyMC-Observer"
    disallowed = _parse_disallowed_packet_types(
        m.get("disallowedPacketTypes", m.get("disallowed_packet_types")),
        where,
    )
    fw_raw = _mqtt_opt_str(m, ("firmwareVersion", "firmware_version"))
    fw_opt: str | None = fw_raw.strip() if fw_raw else None
    return LetsmeshModuleConfig(
        enabled=enabled,
        qos=qos,
        queue_max=queue_max,
        reconnect_min_sec=rmin,
        reconnect_max_sec=rmax,
        keepalive=keepalive,
        client_id=client_id,
        jwt_ttl_sec=jwt_ttl,
        brokers=brokers,
        owner_public_key=owner_public_key,
        owner_email=owner_email,
        status_interval=status_interval,
        model=model,
        firmware_version=fw_opt,
        disallowed_packet_type_codes=disallowed,
    )


def _require_croniter(where: str) -> Any:
    try:
        from croniter import croniter  # noqa: PLC0415
    except ImportError as e:  # pragma: no cover
        raise ConfigError(
            f"{where}: repeater_telemetry_mqtt requires optional dependency croniter. "
            "Install with: uv sync --extra repeater_telemetry"
        ) from e
    return croniter


def _validate_cron_expression(croniter_cls: Any, expr: str, where: str) -> None:
    s = expr.strip()
    if not s:
        raise ConfigError(f"{where}: cron must be a non-empty string")
    try:
        croniter_cls(s, datetime.now(timezone.utc))
    except (KeyError, ValueError) as e:
        raise ConfigError(f"{where}: invalid cron expression {s!r}: {e}") from e


def _parse_repeater_telemetry_mqtt_module(m: Mapping[str, Any], where: str) -> RepeaterTelemetryMqttModuleConfig:
    enabled = bool(m.get("enabled", True))
    host = str(m.get("host", "")).strip()
    port = _mqtt_int_field(m, "port", default=1883, where=where)
    if not (1 <= port <= 65535):
        raise ConfigError(f"{where}: port must be between 1 and 65535")
    username = str(m.get("username", "")).strip() if m.get("username") is not None else ""
    password = str(m.get("password", "")) if m.get("password") is not None else ""
    qos = _mqtt_int_field(m, "qos", default=0, where=where)
    if qos not in (0, 1, 2):
        raise ConfigError(f"{where}: qos must be 0, 1, or 2")
    keepalive = _mqtt_int_field(m, "keepalive", default=120, where=where)
    if keepalive < 5:
        raise ConfigError(f"{where}: keepalive must be >= 5")
    client_id = _mqtt_opt_str(m, ("clientId", "client_id"))
    use_tls = bool(m.get("useTls", m.get("use_tls", False)))
    rmin = float(m.get("reconnectMinSec", m.get("reconnect_min_sec", 1.0)))
    rmax = float(m.get("reconnectMaxSec", m.get("reconnect_max_sec", 60.0)))
    if rmin <= 0 or rmax <= 0 or rmin > rmax:
        raise ConfigError(f"{where}: reconnectMinSec/reconnectMaxSec must be positive and min <= max")
    cron_raw = _mqtt_first_str(m, ("cron",))
    tz_raw = _mqtt_opt_str(m, ("timezone", "time_zone", "timeZone"))
    tz_norm = tz_raw.strip() if tz_raw else None
    if tz_norm == "":
        tz_norm = None
    jraw = m.get("jitterMaxSec", m.get("jitter_max_sec", 0.0))
    if isinstance(jraw, bool):
        raise ConfigError(f"{where}: jitterMaxSec must be a number, not bool")
    jitter_max_sec = float(jraw) if jraw is not None else 0.0
    if jitter_max_sec < 0:
        raise ConfigError(f"{where}: jitterMaxSec must be >= 0")
    run_on_start = bool(m.get("runOnStart", m.get("run_on_start", True)))
    ha_discovery = bool(
        m.get(
            "homeAssistantDiscovery",
            m.get("home_assistant_discovery", m.get("haDiscovery", m.get("ha_discovery", False))),
        )
    )
    ha_prefix_keys = (
        "homeAssistantDiscoveryPrefix",
        "home_assistant_discovery_prefix",
        "haDiscoveryPrefix",
        "ha_discovery_prefix",
    )
    ha_prefix_explicit = False
    ha_prefix_value: str | None = None
    for key in ha_prefix_keys:
        if key in m:
            ha_prefix_explicit = True
            raw = m.get(key)
            ha_prefix_value = "" if raw is None else str(raw).strip()
            break
    if ha_prefix_explicit:
        if not ha_prefix_value:
            raise ConfigError(f"{where}: homeAssistantDiscoveryPrefix must be non-empty")
        ha_prefix = ha_prefix_value
    else:
        ha_prefix = "homeassistant"

    if enabled:
        if not host:
            raise ConfigError(f"{where}: host is required when repeater_telemetry_mqtt is enabled")
        croniter_cls = _require_croniter(where)
        _validate_cron_expression(croniter_cls, cron_raw, f"{where}.cron")
        if tz_norm is not None:
            try:
                ZoneInfo(tz_norm)
            except ZoneInfoNotFoundError as e:
                raise ConfigError(f"{where}: unknown timezone {tz_norm!r}") from e

    return RepeaterTelemetryMqttModuleConfig(
        enabled=enabled,
        host=host,
        port=port,
        username=username,
        password=password,
        qos=qos,
        keepalive=keepalive,
        client_id=client_id,
        use_tls=use_tls,
        reconnect_min_sec=rmin,
        reconnect_max_sec=rmax,
        cron=cron_raw.strip() if cron_raw else "",
        timezone=tz_norm,
        jitter_max_sec=jitter_max_sec,
        run_on_start=run_on_start,
        home_assistant_discovery=ha_discovery,
        home_assistant_discovery_prefix=ha_prefix,
    )


def _enabled_repeater_count(app: AppConfig) -> int:
    return sum(1 for r in app.repeaters if r.enabled)


def _validate_app_config(app: AppConfig) -> None:
    if any(isinstance(m, LetsmeshModuleConfig) and m.enabled for m in app.service.modules):
        if not app.node.iata:
            raise ConfigError(
                "node.iata is required (three letters, e.g. LAX) when an enabled letsmesh module is configured"
            )
    if any(isinstance(m, RepeaterTelemetryMqttModuleConfig) and m.enabled for m in app.service.modules):
        if _enabled_repeater_count(app) == 0:
            raise ConfigError(
                "At least one enabled repeater is required when repeater_telemetry_mqtt is enabled"
            )


def _parse_service(raw: Any) -> ServiceConfig:
    m = _require_mapping(raw, "service") if raw is not None else {}
    level = str(m.get("logLevel", "INFO")).upper().strip() or "INFO"
    if "modules" not in m or m.get("modules") is None:
        modules: list[ServiceModuleConfig] = [LoggingModuleConfig(enabled=True)]
    else:
        modules = _parse_modules_list(m.get("modules"), "service.modules")
    return ServiceConfig(log_level=level, modules=modules)


def load_config_dict(data: Mapping[str, Any]) -> AppConfig:
    """Parse an already-loaded JSON object."""
    app = AppConfig(
        node=_parse_node(data.get("node")),
        radio=_parse_radio(data.get("radio")),
        service=_parse_service(data.get("service")),
        repeaters=_parse_repeaters(data.get("repeaters")),
    )
    _validate_app_config(app)
    return app


def load_config_path(path: Path) -> AppConfig:
    """Load JSON from path."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise ConfigError(f"cannot read config file {path}: {e}") from e
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as e:
        raise ConfigError(f"invalid JSON in {path}: {e}") from e
    return load_config_dict(_require_mapping(raw, "root"))


def default_config_path() -> Path:
    """Resolve config path from MC_OBSERVER_CONFIG or ./config.json."""
    env = os.environ.get("MC_OBSERVER_CONFIG", "").strip()
    if env:
        return Path(env).expanduser()
    return Path("config.json")


def mesh_node_config_dict(app: AppConfig) -> dict[str, Any]:
    """Subset passed to pyMC_Core MeshNode ``config`` (node + radio params for handlers)."""
    r = app.radio
    radio_section: dict[str, Any] = {
        "driver": r.driver,
        "profile": r.profile,
    }
    if r.frequency is not None:
        radio_section["frequency"] = r.frequency
    if r.tx_power is not None:
        radio_section["tx_power"] = r.tx_power
    if r.spreading_factor is not None:
        radio_section["spreading_factor"] = r.spreading_factor
    if r.bandwidth is not None:
        radio_section["bandwidth"] = r.bandwidth
    if r.coding_rate is not None:
        radio_section["coding_rate"] = r.coding_rate
    if r.preamble_length is not None:
        radio_section["preamble_length"] = r.preamble_length
    return {"node": {"name": app.node.name}, "radio": radio_section}
