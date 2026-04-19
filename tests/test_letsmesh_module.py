"""LetsMesh relay module (mocked broker)."""

from __future__ import annotations

import asyncio
import json
import ssl
from unittest.mock import AsyncMock, MagicMock, patch

from pymc_core.protocol import LocalIdentity
from pymc_core.protocol.constants import PH_TYPE_SHIFT
from pymc_core.protocol.utils import PAYLOAD_TYPES

from pymc_observer.config import AppConfig, LetsmeshModuleConfig, NodeConfig, RadioConfig, ServiceConfig
from pymc_observer.events import build_packet_event
from pymc_observer.letsmesh_node_info import build_letsmesh_publish_context
from pymc_observer.modules.letsmesh import LetsmeshRelayModule


def _ctx_for(cfg: LetsmeshModuleConfig, *, node_name: str = "relay-test"):
    app = AppConfig(
        node=NodeConfig(name=node_name, iata="LAX"),
        radio=RadioConfig(),
        service=ServiceConfig(modules=[]),
        repeaters=[],
    )
    return app, build_letsmesh_publish_context(app, cfg, app_version="0.test")


class _FakePkt:
    def __init__(self, *, payload_type: int = 0, route: int = 1) -> None:
        ver = 0
        self.header = (payload_type << PH_TYPE_SHIFT) | (ver << 6) | route
        self.payload = bytearray()
        self._rssi = None
        self._snr = None

    def get_route_type(self) -> int:
        return self.header & 0x03

    def calculate_packet_hash(self) -> bytes:
        return b"\x01\x02\x03\x04"


def test_letsmesh_publishes_to_dual_stack():
    cfg = LetsmeshModuleConfig(enabled=True, queue_max=10)
    app, ctx = _ctx_for(cfg)
    log = MagicMock()
    identity = LocalIdentity()
    pk = identity.get_public_key().hex()
    mod = LetsmeshRelayModule(
        cfg,
        log,
        identity=identity,
        iata="LAX",
        public_key_hex=pk,
        node_name=app.node.name,
        publish_context=ctx,
        stats_provider=None,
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

    expect_topic = f"meshcore/LAX/{pk.upper()}/packets"
    assert published
    for t, _ in published:
        if t == expect_topic:
            break
    else:
        raise AssertionError(f"missing topic {expect_topic!r} in {published!r}")

    payloads = [p for t, p in published if t == expect_topic]
    assert payloads
    bodies = [json.loads(p.decode()) for p in payloads]
    assert any(b.get("origin") == "relay-test" and b.get("packet_type") == "4" for b in bodies)
    assert any(b.get("origin") == "o" for b in bodies)
    assert all(b["type"] == "PACKET" for b in bodies)
    assert all("score" in b and "duration" in b for b in bodies)


def test_letsmesh_mqtt_username_is_v1_prefixed_pubkey():
    """meshcore-mqtt-broker expects ``v1_<64-HEX-UPPERCASE-PUBKEY>`` as MQTT username."""
    cfg = LetsmeshModuleConfig(enabled=True, queue_max=10)
    app, ctx = _ctx_for(cfg)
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
        publish_context=ctx,
        stats_provider=None,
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
    app, ctx = _ctx_for(cfg)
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
        publish_context=ctx,
        stats_provider=None,
    )
    mod._queue.put_nowait([(f"meshcore/LAX/{pk.upper()}/packets", b"x")])
    pkt = _FakePkt()
    ev = build_packet_event(pkt, b"\x01", origin="o", origin_id=pk)
    asyncio.run(mod.handle_packet(ev))
    assert mod._queue.qsize() == 1


def test_letsmesh_skips_disallowed_packet_type():
    advert_code = next(code for code, name in PAYLOAD_TYPES.items() if name == "ADVERT")
    cfg = LetsmeshModuleConfig(
        enabled=True,
        queue_max=10,
        disallowed_packet_type_codes=frozenset({advert_code}),
    )
    app, ctx = _ctx_for(cfg)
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
        publish_context=ctx,
        stats_provider=None,
    )
    pkt = _FakePkt(payload_type=4)
    ev = build_packet_event(pkt, b"\x01", origin="o", origin_id=pk)
    asyncio.run(mod.handle_packet(ev))
    assert mod._queue.empty()
