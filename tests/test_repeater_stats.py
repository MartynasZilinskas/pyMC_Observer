"""RepeaterStats decode and status formatting."""

from __future__ import annotations

import struct

import pytest

from pymc_observer.formatting import format_repeater_status_oneline, format_repeater_status_report
from pymc_observer.repeater_stats import decode_repeater_status_payload


def _pack_stats_blob(
    *,
    batt_mv: int = 3700,
    txq: int = 2,
    noise: int = -118,
    rssi: int = -45,
    n_rx: int = 100,
    n_tx: int = 50,
    air: int = 10,
    up: int = 3600,
    sf: int = 5,
    sd: int = 4,
    rf: int = 30,
    rd: int = 20,
    err: int = 0,
    snr_x4: int = 8,
    ddup: int = 1,
    fdup: int = 2,
    rx_air: int = 3,
    rx_err: int = 0,
) -> bytes:
    return struct.pack(
        "<HHhhIIIIIIIIHhHHII",
        batt_mv,
        txq,
        noise,
        rssi,
        n_rx,
        n_tx,
        air,
        up,
        sf,
        sd,
        rf,
        rd,
        err,
        snr_x4,
        ddup,
        fdup,
        rx_air,
        rx_err,
    )


def test_decode_repeater_status_payload_roundtrip():
    ts = 0xAABBCCDD
    prefix = struct.pack("<I", ts)
    blob = _pack_stats_blob()
    raw = prefix + blob
    st = decode_repeater_status_payload(raw)
    assert st["reflected_timestamp"] == ts
    assert st["batt_milli_volts"] == 3700
    assert st["curr_tx_queue_len"] == 2
    assert st["noise_floor"] == -118
    assert st["last_rssi"] == -45
    assert st["n_packets_recv"] == 100
    assert st["n_packets_sent"] == 50
    assert st["total_air_time_secs"] == 10
    assert st["total_up_time_secs"] == 3600
    assert st["n_sent_flood"] == 5
    assert st["n_sent_direct"] == 4
    assert st["n_recv_flood"] == 30
    assert st["n_recv_direct"] == 20
    assert st["err_events"] == 0
    assert st["last_snr"] == 2.0  # 8 / 4
    assert st["n_direct_dups"] == 1
    assert st["n_flood_dups"] == 2
    assert st["total_rx_air_time_secs"] == 3
    assert st["n_recv_errors"] == 0


def test_decode_repeater_status_payload_too_short():
    with pytest.raises(ValueError, match="too short"):
        decode_repeater_status_payload(b"\x00" * 20)


def test_format_repeater_status_oneline_contains_keys():
    st = decode_repeater_status_payload(struct.pack("<I", 1) + _pack_stats_blob())
    line = format_repeater_status_oneline(st)
    assert "Batt=3.70V" in line
    assert "TxQ=2" in line


def test_format_repeater_status_report_multiline():
    st = decode_repeater_status_payload(struct.pack("<I", 42) + _pack_stats_blob())
    text = format_repeater_status_report(st, alias="r1", public_key="AB" * 32)
    assert "repeater:  r1" in text
    assert "AB" * 32 in text
    assert "reflected_timestamp:   42" in text
