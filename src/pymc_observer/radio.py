"""Construct SX1262 radio instances from application config."""

from __future__ import annotations

from typing import Any

from pymc_core.hardware.sx1262_wrapper import SX1262Radio, create_sx1262_radio

from pymc_observer.config import ConfigError, RadioConfig


def _profile_defaults(profile: str) -> dict[str, Any]:
    """Defaults aligned with pyMC_Core docs for supported HATs."""
    if profile == "waveshare":
        return {
            "bus_id": 0,
            "cs_id": 0,
            "cs_pin": 21,
            "reset_pin": 18,
            "busy_pin": 20,
            "irq_pin": 16,
            "txen_pin": 6,
            "rxen_pin": -1,
            "frequency": 869_525_000,
            "tx_power": 22,
            "spreading_factor": 11,
            "bandwidth": 250_000,
            "coding_rate": 5,
            "preamble_length": 17,
            "is_waveshare": True,
        }
    if profile == "uconsole":
        return {
            "bus_id": 1,
            "cs_id": 0,
            "cs_pin": -1,
            "reset_pin": 25,
            "busy_pin": 24,
            "irq_pin": 26,
            "txen_pin": -1,
            "rxen_pin": -1,
            "frequency": 915_000_000,
            "tx_power": 22,
            "spreading_factor": 11,
            "bandwidth": 250_000,
            "coding_rate": 5,
            "preamble_length": 17,
            "is_waveshare": False,
        }
    if profile == "meshadv-mini":
        return {
            "bus_id": 0,
            "cs_id": 0,
            "cs_pin": 8,
            "reset_pin": 24,
            "busy_pin": 20,
            "irq_pin": 16,
            "txen_pin": -1,
            "rxen_pin": 12,
            "frequency": 910_525_000,
            "tx_power": 22,
            "spreading_factor": 7,
            "bandwidth": 62_500,
            "coding_rate": 5,
            "preamble_length": 17,
            "is_waveshare": False,
        }
    raise ConfigError(f"unknown profile: {profile!r}")


def _merge(base: dict[str, Any], radio: RadioConfig) -> dict[str, Any]:
    out = dict(base)
    if radio.frequency is not None:
        out["frequency"] = radio.frequency
    if radio.tx_power is not None:
        out["tx_power"] = radio.tx_power
    if radio.spreading_factor is not None:
        out["spreading_factor"] = radio.spreading_factor
    if radio.bandwidth is not None:
        out["bandwidth"] = radio.bandwidth
    if radio.coding_rate is not None:
        out["coding_rate"] = radio.coding_rate
    if radio.preamble_length is not None:
        out["preamble_length"] = radio.preamble_length
    for key in (
        "bus_id",
        "cs_id",
        "cs_pin",
        "reset_pin",
        "busy_pin",
        "irq_pin",
        "txen_pin",
        "rxen_pin",
    ):
        v = getattr(radio, key)
        if v is not None:
            out[key] = v
    if radio.is_waveshare is not None:
        out["is_waveshare"] = radio.is_waveshare
    return out


def build_sx1262_radio(radio: RadioConfig) -> SX1262Radio:
    """Build an SX1262 radio via pyMC_Core's ``create_sx1262_radio`` (pins + ``is_waveshare``)."""
    if radio.driver != "sx1262":
        raise ConfigError("only sx1262 driver is supported")
    params = _merge(_profile_defaults(radio.profile), radio)
    return create_sx1262_radio(
        bus_id=params["bus_id"],
        cs_id=params["cs_id"],
        cs_pin=params["cs_pin"],
        reset_pin=params["reset_pin"],
        busy_pin=params["busy_pin"],
        irq_pin=params["irq_pin"],
        txen_pin=params["txen_pin"],
        rxen_pin=params["rxen_pin"],
        frequency=params["frequency"],
        tx_power=params["tx_power"],
        spreading_factor=params["spreading_factor"],
        bandwidth=params["bandwidth"],
        coding_rate=params["coding_rate"],
        preamble_length=params["preamble_length"],
        is_waveshare=bool(params["is_waveshare"]),
    )
