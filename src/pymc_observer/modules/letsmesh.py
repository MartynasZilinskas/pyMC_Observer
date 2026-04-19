"""LetsMesh.net packet analyzer: dual-region WebSocket MQTT with fixed hosts and topic layout."""

from __future__ import annotations

import asyncio
import json
import logging
import ssl
from collections.abc import Sequence
from typing import Any

from pymc_core.protocol import LocalIdentity

from pymc_observer.config import LetsmeshModuleConfig
from pymc_observer.events import PacketEvent
from pymc_observer.letsmesh_jwt import build_mqtt_password_jwt


def _require_aiomqtt() -> Any:
    try:
        import aiomqtt
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "LetsMesh module requires the optional dependency. Install with:\n"
            "  uv sync --extra mqtt\n"
            "or: pip install 'pymc-observer[mqtt]'"
        ) from e
    return aiomqtt


# LetsMesh.net packet analyzer endpoints (hardcoded).
_LETSMESH_BROKERS: tuple[tuple[str, int, str], ...] = (
    ("mqtt-us-v1.letsmesh.net", 443, "mqtt-us-v1.letsmesh.net"),
    ("mqtt-eu-v1.letsmesh.net", 443, "mqtt-eu-v1.letsmesh.net"),
)

_WEBSOCKET_PATH = "/mqtt"


class LetsmeshRelayModule:
    """Publish observed packets to US and EU LetsMesh brokers (WSS + JWT password)."""

    def __init__(
        self,
        cfg: LetsmeshModuleConfig,
        log: logging.Logger,
        *,
        identity: LocalIdentity,
        iata: str,
        public_key_hex: str,
    ) -> None:
        self._cfg = cfg
        self._log = log.getChild("letsmesh")
        self._identity = identity
        self._iata = iata.upper()
        self._public_key_hex = public_key_hex
        self._topic_status = f"meshcore/{self._iata}/{self._public_key_hex}/status"
        self._topic_packets = f"meshcore/{self._iata}/{self._public_key_hex}/packets"
        self._queue: asyncio.Queue[list[tuple[str, bytes]]] = asyncio.Queue(maxsize=cfg.queue_max)
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def _client_cm(self, aiomqtt: Any, host: str, port: int, audience: str, tls: ssl.SSLContext) -> Any:
        pwd = build_mqtt_password_jwt(
            self._identity,
            audience,
            ttl_sec=float(self._cfg.jwt_ttl_sec),
        )
        # meshcore-mqtt-broker (LetsMesh) expects username ``v1_<64-HEX-PUBKEY>`` — see meshcore-mqtt-broker README.
        mqtt_username = f"v1_{self._public_key_hex.upper()}"
        return aiomqtt.Client(
            host,
            port,
            transport="websockets",
            tls_context=tls,
            websocket_path=_WEBSOCKET_PATH,
            username=mqtt_username,
            password=pwd,
            identifier=self._cfg.client_id,
            keepalive=self._cfg.keepalive,
        )

    async def start(self) -> None:
        aiomqtt = _require_aiomqtt()
        self._stop.clear()
        self._task = asyncio.create_task(self._run_loop(aiomqtt), name="pymc_observer_letsmesh")

    async def handle_packet(self, event: PacketEvent) -> None:
        batch: list[tuple[str, bytes]] = [
            (
                self._topic_packets,
                json.dumps(event.to_packet_dict(), separators=(",", ":")).encode("utf-8"),
            )
        ]
        try:
            self._queue.put_nowait(batch)
        except asyncio.QueueFull:
            self._log.warning("LetsMesh queue full; dropping packet (max=%s)", self._cfg.queue_max)

    async def aclose(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run_loop(self, aiomqtt: Any) -> None:
        backoff = self._cfg.reconnect_min_sec
        tls = ssl.create_default_context()
        h0, p0, aud0 = _LETSMESH_BROKERS[0]
        h1, p1, aud1 = _LETSMESH_BROKERS[1]
        while not self._stop.is_set():
            try:
                cm0 = self._client_cm(aiomqtt, h0, p0, aud0, tls)
                cm1 = self._client_cm(aiomqtt, h1, p1, aud1, tls)
                async with cm0 as c_us, cm1 as c_eu:
                    backoff = self._cfg.reconnect_min_sec
                    self._log.info("LetsMesh connected (US + EU WebSocket MQTT)")
                    clients: Sequence[Any] = (c_us, c_eu)
                    for c in clients:
                        try:
                            st = json.dumps(
                                {"status": "online", "component": "pymc-observer"},
                                separators=(",", ":"),
                            ).encode("utf-8")
                            await c.publish(self._topic_status, st, qos=self._cfg.qos)
                        except Exception as e:
                            self._log.debug("status publish failed: %s", e)
                    await self._pump_dual(clients)
            except asyncio.CancelledError:
                break
            except Exception as e:
                if self._stop.is_set():
                    break
                self._log.warning("LetsMesh session error: %s", e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2.0, self._cfg.reconnect_max_sec)

    async def _pump_dual(self, clients: Sequence[Any]) -> None:
        while not self._stop.is_set():
            try:
                batch = await asyncio.wait_for(self._queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                continue
            for topic, payload in batch:
                if self._stop.is_set():
                    return
                for c in clients:
                    try:
                        await c.publish(topic, payload, qos=self._cfg.qos)
                    except Exception as e:
                        self._log.debug("publish failed: %s", e)
