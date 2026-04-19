"""Repeater-style ``PacketRecord`` JSON plus LetsMesh ``_process_packet`` envelope for MQTT."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pymc_observer.events import PacketEvent


def _route_short(route_type_code: int) -> str:
    """Match pyMC_Repeater ``PacketRecord.from_packet_record`` route_map."""
    route_map = {1: "F", 2: "D"}
    return route_map.get(route_type_code, str(route_type_code))


def _format_date_repeater_style(dt_local: datetime) -> str:
    """GNU ``%-d/%-m/%Y`` when supported; else zero-padded ``%d/%m/%Y``."""
    try:
        return dt_local.strftime("%-d/%-m/%Y")
    except ValueError:
        return dt_local.strftime("%d/%m/%Y")


def packet_record_inner_dict(event: PacketEvent, *, origin_id_canonical: str) -> dict[str, Any]:
    """Field set aligned with pyMC_Repeater ``PacketRecord`` ``to_dict()`` (no outer envelope)."""
    dt = datetime.fromisoformat(event.timestamp_iso.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    local = dt.astimezone()
    snr_s = "" if event.snr is None else str(event.snr)
    rssi_s = "" if event.rssi is None else str(event.rssi)
    return {
        "origin": event.origin,
        "origin_id": origin_id_canonical,
        "timestamp": event.timestamp_iso,
        "type": "PACKET",
        "direction": "rx",
        "time": local.strftime("%H:%M:%S"),
        "date": _format_date_repeater_style(local),
        "len": str(len(event.raw_bytes)),
        "packet_type": str(event.packet_type_code),
        "route": _route_short(event.route_type_code),
        "payload_len": str(event.payload_len),
        "raw": event.raw_hex(),
        "SNR": snr_s,
        "RSSI": rssi_s,
        "score": "0",
        "duration": "0",
        "hash": event.packet_hash_hex or "",
    }


def wrap_letsmesh_mqtt_packet(inner: dict[str, Any], *, origin_id_upper: str) -> dict[str, Any]:
    """Outer envelope matching repeater ``_process_packet`` / ``publish_packet``."""
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return {"timestamp": now, "origin_id": origin_id_upper, **inner}


def letsmesh_mqtt_payload_from_event(event: PacketEvent, *, origin_id_upper: str) -> dict[str, Any]:
    """Full MQTT JSON for ``.../packets`` (inner PacketRecord + envelope)."""
    inner = packet_record_inner_dict(event, origin_id_canonical=origin_id_upper)
    return wrap_letsmesh_mqtt_packet(inner, origin_id_upper=origin_id_upper)
