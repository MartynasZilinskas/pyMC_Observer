"""Repeater-shaped LetsMesh MQTT packet JSON."""

from __future__ import annotations

from pymc_core.protocol.constants import PH_TYPE_SHIFT

from pymc_observer.events import build_packet_event
from pymc_observer.letsmesh_packet_record import letsmesh_mqtt_payload_from_event


class _Pkt:
    def __init__(self, ptype: int, route: int) -> None:
        ver = 0
        self.header = (ptype << PH_TYPE_SHIFT) | (ver << 6) | route
        self.payload = bytearray(b"x")
        self._rssi = -10
        self._snr = 3.5

    def get_route_type(self) -> int:
        return self.header & 0x03

    def calculate_packet_hash(self) -> bytes:
        return b"\xaa" * 8


def test_letsmesh_payload_route_short_and_score_duration() -> None:
    pk = "ab" * 32
    ev = build_packet_event(_Pkt(1, 1), b"\x01\x02", origin="n", origin_id=pk)
    d = letsmesh_mqtt_payload_from_event(ev, origin_id_upper=pk.upper())
    assert d["route"] == "F"
    assert d["score"] == "0"
    assert d["duration"] == "0"
    assert d["origin_id"] == pk.upper()
    assert "timestamp" in d


def test_letsmesh_payload_route_direct_is_d() -> None:
    pk = "cd" * 32
    ev = build_packet_event(_Pkt(1, 2), b"\x03", origin="n", origin_id=pk)
    d = letsmesh_mqtt_payload_from_event(ev, origin_id_upper=pk.upper())
    assert d["route"] == "D"
