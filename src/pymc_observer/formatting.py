"""Console formatting for repeaters and observed packets."""

from __future__ import annotations

from pymc_core.protocol.constants import PH_TYPE_SHIFT
from pymc_core.protocol.utils import PAYLOAD_TYPES, ROUTE_TYPES, format_packet_info

from pymc_observer.config import RepeaterConfig
from pymc_observer.events import PacketEvent


def format_repeater_line(r: RepeaterConfig) -> str:
    path_s = "direct" if not r.path else " -> ".join(r.path)
    en = "yes" if r.enabled else "no"
    return f"{r.alias:16}  enabled={en:3}  path={path_s}  publicKey={r.public_key}"


def format_repeater_detail(r: RepeaterConfig) -> str:
    c = r.credentials
    wire = c.login_password()
    if not wire:
        wire_desc = "(empty)"
    else:
        wire_desc = f"(set, {len(wire)} characters)"
    lines = [
        f"alias:      {r.alias}",
        f"enabled:    {r.enabled}",
        f"publicKey:  {r.public_key}",
        f"path:       {'(direct)' if not r.path else ' -> '.join(r.path)}",
        "credentials (MeshCore login sends one wire password per attempt):",
        f"  login:      {wire_desc}  [from: {c.login_password_source()}]",
        f"  password key in JSON: {'yes' if c.explicit_password is not None else 'no'}",
        f"  guest key in JSON:    {'yes' if c.guest_key_present else 'no'}",
        f"  admin key in JSON:    {'yes' if c.admin_key_present else 'no'}",
    ]
    return "\n".join(lines)


def format_repeater_status_oneline(stats: dict) -> str:
    """Compact one-line summary (also used as pyMC_Core protocol ``formatted`` text)."""
    v = stats["batt_milli_volts"] / 1000.0
    return (
        f"Batt={v:.2f}V TxQ={stats['curr_tx_queue_len']} "
        f"noise={stats['noise_floor']} RSSI={stats['last_rssi']} "
        f"SNR={stats['last_snr']:.1f}dB "
        f"rx={stats['n_packets_recv']} tx={stats['n_packets_sent']} "
        f"air={stats['total_air_time_secs']}s up={stats['total_up_time_secs']}s "
        f"rxAir={stats['total_rx_air_time_secs']}s err={stats['err_events']} "
        f"rxErr={stats['n_recv_errors']} dups={stats['n_direct_dups']}/{stats['n_flood_dups']}"
    )


def format_repeater_status_report(stats: dict, *, alias: str, public_key: str) -> str:
    """Multi-line repeater status report for CLI output."""
    lines = [
        f"repeater:  {alias}",
        f"publicKey: {public_key}",
        "",
        f"  reflected_timestamp:   {stats['reflected_timestamp']}",
        f"  batt_milli_volts:      {stats['batt_milli_volts']}  ({stats['batt_milli_volts'] / 1000.0:.3f} V)",
        f"  curr_tx_queue_len:     {stats['curr_tx_queue_len']}",
        f"  noise_floor:           {stats['noise_floor']}",
        f"  last_rssi:             {stats['last_rssi']} dBm",
        f"  last_snr:              {stats['last_snr']:.2f} dB",
        "",
        f"  n_packets_recv:        {stats['n_packets_recv']}",
        f"  n_packets_sent:        {stats['n_packets_sent']}",
        f"  n_recv_flood:          {stats['n_recv_flood']}",
        f"  n_recv_direct:         {stats['n_recv_direct']}",
        f"  n_sent_flood:          {stats['n_sent_flood']}",
        f"  n_sent_direct:         {stats['n_sent_direct']}",
        "",
        f"  total_air_time_secs:   {stats['total_air_time_secs']}",
        f"  total_rx_air_time_secs:{stats['total_rx_air_time_secs']}",
        f"  total_up_time_secs:    {stats['total_up_time_secs']}",
        "",
        f"  err_events:            {stats['err_events']}",
        f"  n_recv_errors:         {stats['n_recv_errors']}",
        f"  n_direct_dups:         {stats['n_direct_dups']}",
        f"  n_flood_dups:          {stats['n_flood_dups']}",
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


def format_packet_event_line(event: PacketEvent, max_raw_hex: int = 64) -> str:
    """Same ``OBS ...`` line shape as :func:`format_observed_packet`, from a :class:`PacketEvent`."""
    raw_hex = event.raw_hex_preview(max_raw_hex)
    return (
        f"OBS {event.packet_info} type={event.packet_type_name} route={event.route_name} "
        f"rssi={event.rssi} snr={event.snr} raw_len={len(event.raw_bytes)} raw={raw_hex}"
    )
