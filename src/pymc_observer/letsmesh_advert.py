"""LetsMesh-only synthetic ADVERT so analyzers classify this node as companion (chat node).

MeshCore advertisement app data uses ``ADVERT_FLAG_IS_CHAT_NODE`` for companion-style nodes.
LetsMesh / ``meshcore-decoder`` derive the displayed role from decoded ADVERT payloads, not
from the small MQTT ``status`` JSON.

This module only builds in-memory packet bytes and a repeater-style MQTT JSON envelope
(via :func:`pymc_observer.letsmesh_packet_record.letsmesh_mqtt_payload_from_event`) —
nothing is sent on LoRa.
"""

from __future__ import annotations

from typing import Any

from pymc_core.protocol import LocalIdentity
from pymc_core.protocol.packet import Packet
from pymc_core.protocol.packet_builder import PacketBuilder

from pymc_observer.events import build_packet_event
from pymc_observer.letsmesh_packet_record import letsmesh_mqtt_payload_from_event


def build_letsmesh_companion_identity_packet_dict(
    identity: LocalIdentity,
    *,
    origin: str,
    origin_id: str,
) -> dict[str, Any]:
    """Return a ``PACKET``-shaped dict for MQTT ``.../packets`` with a signed ADVERT payload.

    The wire bytes are produced by :meth:`pymc_core.protocol.packet_builder.PacketBuilder.create_self_advert`,
    which sets ``ADVERT_FLAG_IS_CHAT_NODE`` (companion role in analyzer tooling).

    Args:
        identity: Observer local identity (signs the advert; pubkey must match ``origin_id``).
        origin: Human-readable name (MQTT ``origin`` field, also embedded in the advert when non-empty).
        origin_id: 64-hex public key for this observer (MQTT ``origin_id``; should match identity).
    """
    pkt_built = PacketBuilder.create_self_advert(identity, origin, route_type="flood")
    raw = pkt_built.write_to()
    pkt = Packet()
    pkt.read_from(raw)
    event = build_packet_event(pkt, raw, origin=origin, origin_id=origin_id)
    return letsmesh_mqtt_payload_from_event(event, origin_id_upper=origin_id.strip().upper())
