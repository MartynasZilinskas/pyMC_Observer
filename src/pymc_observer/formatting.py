"""Console formatting for repeaters and observed packets."""

from __future__ import annotations

from pymc_core.protocol.utils import PAYLOAD_TYPES, ROUTE_TYPES, format_packet_info

from pymc_observer.config import RepeaterConfig


def format_repeater_line(r: RepeaterConfig) -> str:
    path_s = "direct" if not r.path else " -> ".join(r.path)
    en = "yes" if r.enabled else "no"
    return f"{r.alias:16}  enabled={en:3}  path={path_s}  publicKey={r.public_key}"


def format_repeater_detail(r: RepeaterConfig) -> str:
    lines = [
        f"alias:      {r.alias}",
        f"enabled:    {r.enabled}",
        f"publicKey:  {r.public_key}",
        f"path:       {'(direct)' if not r.path else ' -> '.join(r.path)}",
        f"credentials:",
        f"  guest:    {r.credentials.guest or '(empty)'}",
        f"  admin:    {r.credentials.admin or '(empty)'}",
    ]
    return "\n".join(lines)


def format_observed_packet(pkt, raw: bytes, max_raw_hex: int = 64) -> str:
    """Human-readable line for dispatcher raw-packet callback."""
    ptype = pkt.header >> PH_TYPE_SHIFT
    type_name = PAYLOAD_TYPES.get(ptype, f"UNKNOWN_{ptype}")
    route_name = ROUTE_TYPES.get(pkt.get_route_type(), f"UNKNOWN_{pkt.get_route_type()}")
    info = format_packet_info(pkt.header, len(pkt.payload))
    rssi = getattr(pkt, "_rssi", None)
    snr = getattr(pkt, "_snr", None)
    raw_hex = raw[:max_raw_hex].hex()
    if len(raw) > max_raw_hex:
        raw_hex += "..."
    return (
        f"OBS {info} type={type_name} route={route_name} "
        f"rssi={rssi} snr={snr} raw_len={len(raw)} raw={raw_hex}"
    )
