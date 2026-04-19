"""PacketEvent normalization."""

from __future__ import annotations

from pymc_core.protocol.constants import PH_TYPE_SHIFT

from pymc_observer.events import build_packet_event
from pymc_observer.formatting import format_observed_packet, format_packet_event_line


class _FakePkt:
    def __init__(self) -> None:
        ptype = 4  # ADVERT
        route = 1  # FLOOD
        ver = 0
        self.header = (ptype << PH_TYPE_SHIFT) | (ver << 6) | route
        self.payload = bytearray(b"abc")
        self._rssi = -70
        self._snr = 11.2

    def get_route_type(self) -> int:
        return self.header & 0x03


def test_build_packet_event_matches_log_line_shape():
    pkt = _FakePkt()
    raw = bytes([0x01, 0x02, 0x03, 0x04])
    ev = build_packet_event(pkt, raw, origin="obs", origin_id="00" * 32)
    line_pkt = format_observed_packet(pkt, raw)
    line_ev = format_packet_event_line(ev)
    assert line_pkt == line_ev
    d = ev.to_packet_dict()
    assert d["type"] == "PACKET"
    assert d["direction"] == "rx"
    assert d["packet_type"] == "4"
    assert d["origin"] == "obs"
    assert d["origin_id"] == "00" * 32
    assert "raw" in d
    r = ev.to_raw_dict()
    assert r["type"] == "RAW"
    assert r["data"] == raw.hex()
