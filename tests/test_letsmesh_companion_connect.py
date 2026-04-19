"""Companion identity MQTT publish on LetsMesh connect (no RF)."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from pymc_core.protocol import LocalIdentity

from pymc_observer.config import LetsmeshModuleConfig
from pymc_observer.modules.letsmesh import LetsmeshRelayModule


def test_letsmesh_publishes_companion_advert_after_connect() -> None:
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
        node_name="companion-node",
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
            await asyncio.sleep(0.08)
            await mod.aclose()

    asyncio.run(_body())

    expect_packets = f"meshcore/LAX/{pk}/packets"
    packet_bodies = [json.loads(p.decode()) for t, p in published if t == expect_packets]
    assert any(
        b.get("packet_type_name") == "ADVERT"
        and b.get("origin") == "companion-node"
        and b.get("origin_id") == pk
        for b in packet_bodies
    )
