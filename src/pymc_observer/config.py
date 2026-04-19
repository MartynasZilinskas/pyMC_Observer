"""Load and validate JSON configuration."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

_HOP_RE = re.compile(r"^[0-9A-Fa-f]{2}$")


@dataclass
class NodeConfig:
    name: str = "observer-node"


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
    return NodeConfig(name=name)


def _parse_service(raw: Any) -> ServiceConfig:
    m = _require_mapping(raw, "service") if raw is not None else {}
    level = str(m.get("logLevel", "INFO")).upper().strip() or "INFO"
    return ServiceConfig(log_level=level)


def load_config_dict(data: Mapping[str, Any]) -> AppConfig:
    """Parse an already-loaded JSON object."""
    return AppConfig(
        node=_parse_node(data.get("node")),
        radio=_parse_radio(data.get("radio")),
        service=_parse_service(data.get("service")),
        repeaters=_parse_repeaters(data.get("repeaters")),
    )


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
