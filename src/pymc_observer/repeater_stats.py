"""Decode MeshCore repeater status (RepeaterStats) from decrypted protocol responses."""

from __future__ import annotations

import struct
from typing import Any, Mapping

# MeshCore examples/simple_repeater/MyMesh.h — REQ_TYPE_GET_STATUS / stats blob
REQ_TYPE_GET_STATUS = 0x01

# 4-byte echoed sender_timestamp prefix + RepeaterStats (56 bytes)
_MIN_STATUS_RESPONSE_LEN = 4 + 56

_REPEATER_STATS_FMT = "<HHhhIIIIIIIIHhHHII"


def decode_repeater_status_payload(decrypted: bytes) -> dict[str, Any]:
    """Parse decrypted PATH payload: ``timestamp_le (4) + RepeaterStats (56)``.

    Raises:
        ValueError: If *decrypted* is too short or struct size mismatches.
    """
    if len(decrypted) < _MIN_STATUS_RESPONSE_LEN:
        raise ValueError(
            f"status response too short: {len(decrypted)} bytes (need >= {_MIN_STATUS_RESPONSE_LEN})"
        )
    reflected_ts = int.from_bytes(decrypted[:4], "little")
    blob = decrypted[4 : 4 + 56]
    if len(blob) != 56:
        raise ValueError("internal: stats blob must be 56 bytes")

    unpacked = struct.unpack(_REPEATER_STATS_FMT, blob)
    (
        batt_milli_volts,
        curr_tx_queue_len,
        noise_floor,
        last_rssi,
        n_packets_recv,
        n_packets_sent,
        total_air_time_secs,
        total_up_time_secs,
        n_sent_flood,
        n_sent_direct,
        n_recv_flood,
        n_recv_direct,
        err_events,
        last_snr_x4,
        n_direct_dups,
        n_flood_dups,
        total_rx_air_time_secs,
        n_recv_errors,
    ) = unpacked

    return {
        "reflected_timestamp": reflected_ts,
        "batt_milli_volts": batt_milli_volts,
        "curr_tx_queue_len": curr_tx_queue_len,
        "noise_floor": noise_floor,
        "last_rssi": last_rssi,
        "n_packets_recv": n_packets_recv,
        "n_packets_sent": n_packets_sent,
        "total_air_time_secs": total_air_time_secs,
        "total_up_time_secs": total_up_time_secs,
        "n_sent_flood": n_sent_flood,
        "n_sent_direct": n_sent_direct,
        "n_recv_flood": n_recv_flood,
        "n_recv_direct": n_recv_direct,
        "err_events": err_events,
        "last_snr": last_snr_x4 / 4.0,
        "n_direct_dups": n_direct_dups,
        "n_flood_dups": n_flood_dups,
        "total_rx_air_time_secs": total_rx_air_time_secs,
        "n_recv_errors": n_recv_errors,
    }


def stats_from_mapping(m: Mapping[str, Any]) -> dict[str, Any]:
    """Copy known repeater status keys into a plain dict (for formatters/tests)."""
    keys = (
        "reflected_timestamp",
        "batt_milli_volts",
        "curr_tx_queue_len",
        "noise_floor",
        "last_rssi",
        "n_packets_recv",
        "n_packets_sent",
        "total_air_time_secs",
        "total_up_time_secs",
        "n_sent_flood",
        "n_sent_direct",
        "n_recv_flood",
        "n_recv_direct",
        "err_events",
        "last_snr",
        "n_direct_dups",
        "n_flood_dups",
        "total_rx_air_time_secs",
        "n_recv_errors",
    )
    return {k: m[k] for k in keys if k in m}
