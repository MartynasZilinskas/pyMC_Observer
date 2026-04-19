"""LetsMesh relay module (mocked broker)."""

from __future__ import annotations

import asyncio
import json
import ssl
from unittest.mock import AsyncMock, MagicMock, patch

from pymc_core.protocol import LocalIdentity

from pymc_observer.config import LetsmeshModuleConfig
from pymc_observer.events import build_packet_event
from pymc_observer.modules.letsmesh import LetsmeshRelayModule


class _FakePkt:
    def __init__(self) -> None:
        self.header = 0x11
        self.payload = bytearray()
        self._rssi = None
        self._snr = None

    def get_route_type(self) -> int:
        return self.header & 0x03

    def calculate_packet_hash(self) -> bytes:
        return b"\x01\x02\x03\x04"


def test_letsmesh_publishes_to_dual_stack():
    cfg = LetsmeshModuleConfig(enabled=True, queue_max=10)
    log = MagicMock()
    identity = LocalIdentity()
    pk = identity.get_public_key().hex()
    mod = LetsmeshRelayModule(
        cfg,
        log,
        identity=identity,
        iata="LAX",
        public_key_hex=pk,
        node_name="relay-test",
    )

    published: list[tuple[str, bytes]] = []

    class _FakeClient:
        publish = AsyncMock(side_effect=lambda topic, payload, qos=0: published.append((topic, payload)))

    class _CM:
        def __init__(self, *a, **k) -> None:
            self._c = _FakeClient()

        async def __aenter__(self) -> _FakeClient:
            return self._c

        async def __aexit__(self, *a: object) -> None:
            return None

    fake_aiomqtt = MagicMock()
    fake_aiomqtt.Client = lambda *a, **k: _CM()

    async def _body() -> None:
        with patch("pymc_observer.modules.letsmesh._require_aiomqtt", return_value=fake_aiomqtt):
            await mod.start()
            pkt = _FakePkt()
            ev = build_packet_event(pkt, b"\xaa\xbb", origin="o", origin_id=pk)
            await mod.handle_packet(ev)
            await asyncio.sleep(0.08)
            await mod.aclose()

    asyncio.run(_body())

    expect_topic = f"meshcore/LAX/{pk}/packets"
    assert published
    for t, _ in published:
        if t == expect_topic:
            break
    else:
        raise AssertionError(f"missing topic {expect_topic!r} in {published!r}")

    payloads = [p for t, p in published if t == expect_topic]
    assert payloads
    bodies = [json.loads(p.decode()) for p in payloads]
    assert any(b.get("origin") == "relay-test" and b.get("packet_type_name") == "ADVERT" for b in bodies)
    assert any(b.get("origin") == "o" for b in bodies)
    assert all(b["type"] == "PACKET" for b in bodies)


def test_letsmesh_mqtt_username_is_v1_prefixed_pubkey():
    """meshcore-mqtt-broker expects ``v1_<64-HEX-UPPERCASE-PUBKEY>`` as MQTT username."""
    cfg = LetsmeshModuleConfig(enabled=True, queue_max=10)
    log = MagicMock()
    identity = LocalIdentity()
    pk = identity.get_public_key().hex()
    mod = LetsmeshRelayModule(
        cfg,
        log,
        identity=identity,
        iata="LAX",
        public_key_hex=pk,
        node_name="relay-test",
    )
    client_kwargs: list[dict] = []

    class _CM:
        async def __aenter__(self) -> MagicMock:
            return MagicMock(publish=AsyncMock())

        async def __aexit__(self, *a: object) -> None:
            return None

    def _capture_client(*_a, **kw: object) -> _CM:
        client_kwargs.append(kw)
        return _CM()

    fake_aiomqtt = MagicMock()
    fake_aiomqtt.Client = _capture_client
    tls = ssl.create_default_context()
    mod._client_cm(fake_aiomqtt, "h.example", 443, "h.example", tls)
    assert client_kwargs[0]["username"] == f"v1_{pk.upper()}"
    assert client_kwargs[0]["password"].count(".") == 2


def test_letsmesh_drops_when_queue_full():
    cfg = LetsmeshModuleConfig(enabled=True, queue_max=1)
    log = MagicMock()
    identity = LocalIdentity()
    pk = identity.get_public_key().hex()
    mod = LetsmeshRelayModule(
        cfg,
        log,
        identity=identity,
        iata="LAX",
        public_key_hex=pk,
        node_name="relay-test",
    )
    mod._queue.put_nowait([("meshcore/LAX/%s/packets" % pk, b"x")])
    pkt = _FakePkt()
    ev = build_packet_event(pkt, b"\x01", origin="o", origin_id=pk)
    asyncio.run(mod.handle_packet(ev))
    assert mod._queue.qsize() == 1
