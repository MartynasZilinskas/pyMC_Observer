"""Synthetic LetsMesh companion ADVERT builder."""

from __future__ import annotations

from pymc_core.protocol import LocalIdentity
from pymc_core.protocol.constants import ADVERT_FLAG_IS_CHAT_NODE
from pymc_core.protocol.packet import Packet

from pymc_observer.letsmesh_advert import build_letsmesh_companion_identity_packet_dict


def test_companion_identity_packet_is_signed_advert_with_chat_flag() -> None:
    identity = LocalIdentity()
    pk = identity.get_public_key().hex()
    d = build_letsmesh_companion_identity_packet_dict(identity, origin="my-observer", origin_id=pk)

    assert d["type"] == "PACKET"
    assert d["packet_type"] == "4"
    assert d["packet_type_name"] == "ADVERT"
    assert d["origin"] == "my-observer"
    assert d["origin_id"] == pk

    raw = bytes.fromhex(d["raw"])
    pkt = Packet()
    assert pkt.read_from(raw) is True
    pl = bytes(pkt.payload)
    assert len(pl) >= 32 + 4 + 64 + 1
    app_data = pl[32 + 4 + 64 :]
    flags = app_data[0]
    assert flags & ADVERT_FLAG_IS_CHAT_NODE
