"""Normalized packet observation events (shared by logging and MQTT modules)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pymc_core.protocol.constants import PH_TYPE_SHIFT
from pymc_core.protocol.utils import PAYLOAD_TYPES, ROUTE_TYPES, format_packet_info


def _packet_hash_hex(pkt) -> str | None:
    try:
        h = pkt.calculate_packet_hash()
        if isinstance(h, (bytes, bytearray)):
            return bytes(h).hex()
    except Exception:
        return None
    return None


@dataclass(frozen=True)
class PacketEvent:
    """One observed mesh packet (from dispatcher raw callback)."""

    origin: str
    origin_id: str
    timestamp_iso: str
    packet_type_code: int
    packet_type_name: str
    route_type_code: int
    route_name: str
    packet_info: str
    raw_bytes: bytes
    rssi: int | float | None
    snr: int | float | None
    payload_len: int
    packet_hash_hex: str | None

    def raw_hex(self) -> str:
        return self.raw_bytes.hex()

    def raw_hex_preview(self, max_len: int = 64) -> str:
        h = self.raw_hex()
        if len(self.raw_bytes) <= max_len:
            return h
        return h[: max_len * 2] + "..."

    def to_packet_dict(self) -> dict[str, Any]:
        """JSON-serializable full packet record for MQTT ``packets`` topic."""
        dt = datetime.fromisoformat(self.timestamp_iso.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local = dt.astimezone()
        return {
            "origin": self.origin,
            "origin_id": self.origin_id,
            "timestamp": self.timestamp_iso,
            "type": "PACKET",
            "direction": "rx",
            "time": local.strftime("%H:%M:%S"),
            "date": local.strftime("%d/%m/%Y"),
            "len": str(len(self.raw_bytes)),
            "packet_type": str(self.packet_type_code),
            "packet_type_name": self.packet_type_name,
            "route": self.route_name,
            "route_type": str(self.route_type_code),
            "payload_len": str(self.payload_len),
            "raw": self.raw_hex(),
            "SNR": "" if self.snr is None else str(self.snr),
            "RSSI": "" if self.rssi is None else str(self.rssi),
            "hash": self.packet_hash_hex or "",
            "packet_info": self.packet_info,
        }

    def to_raw_dict(self) -> dict[str, Any]:
        """Minimal payload for MQTT ``raw`` topic."""
        return {
            "origin": self.origin,
            "origin_id": self.origin_id,
            "timestamp": self.timestamp_iso,
            "type": "RAW",
            "data": self.raw_hex(),
        }


def build_packet_event(
    pkt,
    raw: bytes,
    *,
    origin: str,
    origin_id: str,
) -> PacketEvent:
    """Build a :class:`PacketEvent` from a pyMC_Core packet object and on-air raw bytes."""
    ptype = pkt.header >> PH_TYPE_SHIFT
    type_name = PAYLOAD_TYPES.get(ptype, f"UNKNOWN_{ptype}")
    route_code = pkt.get_route_type()
    route_name = ROUTE_TYPES.get(route_code, f"UNKNOWN_{route_code}")
    info = format_packet_info(pkt.header, len(pkt.payload))
    rssi = getattr(pkt, "_rssi", None)
    snr = getattr(pkt, "_snr", None)
    now = datetime.now(timezone.utc)
    ts = now.isoformat().replace("+00:00", "Z")
    ph = _packet_hash_hex(pkt)
    if not ph:
        ph = hashlib.sha256(raw).hexdigest()[:16]
    return PacketEvent(
        origin=origin,
        origin_id=origin_id,
        timestamp_iso=ts,
        packet_type_code=int(ptype),
        packet_type_name=type_name,
        route_type_code=int(route_code),
        route_name=route_name,
        packet_info=info,
        raw_bytes=bytes(raw),
        rssi=rssi,
        snr=snr,
        payload_len=len(pkt.payload),
        packet_hash_hex=ph,
    )
