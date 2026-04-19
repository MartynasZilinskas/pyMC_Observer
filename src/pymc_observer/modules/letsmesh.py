"""LetsMesh.net packet analyzer: dual-region WebSocket MQTT with fixed hosts and topic layout."""

from __future__ import annotations

import asyncio
import json
import logging
import ssl
import time
from collections.abc import Callable, Sequence
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from typing import Any

from pymc_core.protocol import LocalIdentity

from pymc_observer.config import LetsmeshModuleConfig
from pymc_observer.events import PacketEvent
from pymc_observer.letsmesh_advert import build_letsmesh_companion_identity_packet_dict
from pymc_observer.letsmesh_jwt import build_mqtt_password_jwt
from pymc_observer.letsmesh_node_info import LetsmeshPublishContext
from pymc_observer.letsmesh_packet_record import letsmesh_mqtt_payload_from_event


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


_WEBSOCKET_PATH = "/mqtt"


def _letsmesh_packet_log_detail(payload: bytes) -> str:
    """Summary for logs, including mesh ``raw`` hex before MQTT publish."""
    try:
        obj = json.loads(payload.decode("utf-8"))
    except Exception:
        return f"decode=failed mqtt_payload_hex={payload.hex()}"
    raw_hex = obj.get("raw")
    if isinstance(raw_hex, str) and raw_hex:
        raw_part = f"raw_hex={raw_hex}"
    elif isinstance(raw_hex, str):
        raw_part = "raw_hex=(empty)"
    else:
        raw_part = f"raw_hex=(none) mqtt_payload_hex={payload.hex()}"
    return (
        f"envelope_ts={obj.get('timestamp')!r} "
        f"type={obj.get('type')!r} "
        f"packet_type={obj.get('packet_type')!r} "
        f"{raw_part}"
    )


class LetsmeshRelayModule:
    """Publish observed packets to configured LetsMesh MQTT brokers (WSS + JWT password)."""

    def __init__(
        self,
        cfg: LetsmeshModuleConfig,
        log: logging.Logger,
        *,
        identity: LocalIdentity,
        iata: str,
        public_key_hex: str,
        node_name: str,
        publish_context: LetsmeshPublishContext,
        stats_provider: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self._cfg = cfg
        self._log = log.getChild("letsmesh")
        self._identity = identity
        self._iata = iata.upper()
        self._public_key_hex = public_key_hex.strip().upper()
        self._node_name = node_name
        self._ctx = publish_context
        self._stats_provider = stats_provider
        self._disallowed = frozenset(publish_context.disallowed_packet_type_codes)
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
            owner=self._cfg.owner_public_key,
            email=self._cfg.owner_email,
        )
        mqtt_username = f"v1_{self._public_key_hex}"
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

    def _status_dict(self, state: str) -> dict[str, Any]:
        if self._stats_provider:
            live = self._stats_provider()
        else:
            live = {"uptime_secs": 0, "packets_sent": 0, "packets_received": 0}
        return {
            "status": state,
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "origin": self._node_name,
            "origin_id": self._public_key_hex,
            "model": self._ctx.model,
            "firmware_version": self._ctx.firmware_version,
            "radio": self._ctx.radio_config,
            "client_version": f"pymc-observer/{self._ctx.app_version}",
            "stats": {
                **live,
                "errors": 0,
                "queue_len": self._queue.qsize(),
            },
        }

    async def _publish_status_all(
        self,
        clients: Sequence[Any],
        broker_hosts: Sequence[str],
        *,
        state: str,
    ) -> None:
        st = json.dumps(self._status_dict(state), separators=(",", ":")).encode("utf-8")
        for c, broker_host in zip(clients, broker_hosts, strict=True):
            try:
                self._log.info(
                    "LetsMesh MQTT status publish broker=%s topic=%s payload=%s payload_hex=%s",
                    broker_host,
                    self._topic_status,
                    st.decode("utf-8"),
                    st.hex(),
                )
                await c.publish(self._topic_status, st, qos=self._cfg.qos)
            except Exception as e:
                self._log.debug("status publish failed: %s", e)

    async def start(self) -> None:
        aiomqtt = _require_aiomqtt()
        self._stop.clear()
        self._task = asyncio.create_task(self._run_loop(aiomqtt), name="pymc_observer_letsmesh")

    async def handle_packet(self, event: PacketEvent) -> None:
        if event.packet_type_code in self._disallowed:
            self._log.debug(
                "Skipping LetsMesh publish for disallowed packet type 0x%02X",
                event.packet_type_code,
            )
            return
        batch: list[tuple[str, bytes]] = [
            (
                self._topic_packets,
                json.dumps(
                    letsmesh_mqtt_payload_from_event(event, origin_id_upper=self._public_key_hex),
                    separators=(",", ":"),
                ).encode("utf-8"),
            )
        ]
        try:
            self._queue.put_nowait(batch)
        except asyncio.QueueFull:
            self._log.warning("LetsMesh queue full; dropping packet (max=%s)", self._cfg.queue_max)

    def _enqueue_companion_identity_packet(self) -> None:
        """Publish a signed ADVERT over MQTT only so LetsMesh classifies this pubkey as companion."""
        try:
            payload = json.dumps(
                build_letsmesh_companion_identity_packet_dict(
                    self._identity,
                    origin=self._node_name,
                    origin_id=self._public_key_hex,
                ),
                separators=(",", ":"),
            ).encode("utf-8")
            self._queue.put_nowait([(self._topic_packets, payload)])
        except asyncio.QueueFull:
            self._log.warning(
                "LetsMesh queue full; dropping companion identity advert (max=%s)", self._cfg.queue_max
            )

    async def aclose(self) -> None:
        self._stop.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=30.0)
            except asyncio.TimeoutError:
                self._log.warning("LetsMesh module shutdown timed out; cancelling task")
                self._task.cancel()
                try:
                    await self._task
                except asyncio.CancelledError:
                    pass
            self._task = None

    async def _run_loop(self, aiomqtt: Any) -> None:
        backoff = self._cfg.reconnect_min_sec
        tls = ssl.create_default_context()
        brokers = self._cfg.brokers
        broker_hosts = tuple(br.host for br in brokers)
        while not self._stop.is_set():
            try:
                async with AsyncExitStack() as stack:
                    clients: list[Any] = []
                    for br in brokers:
                        cm = self._client_cm(aiomqtt, br.host, br.port, br.audience, tls)
                        c = await stack.enter_async_context(cm)
                        clients.append(c)
                    backoff = self._cfg.reconnect_min_sec
                    self._log.info(
                        "LetsMesh connected (%d broker(s) WebSocket MQTT): %s",
                        len(brokers),
                        ", ".join(broker_hosts),
                    )
                    clients_t: Sequence[Any] = tuple(clients)
                    await self._publish_status_all(clients_t, broker_hosts, state="online")
                    self._enqueue_companion_identity_packet()
                    await self._session_work(clients_t, broker_hosts)
                    if self._stop.is_set():
                        await self._publish_status_all(clients_t, broker_hosts, state="offline")
                        await asyncio.sleep(0.5)
            except asyncio.CancelledError:
                break
            except Exception as e:
                if self._stop.is_set():
                    break
                self._log.warning("LetsMesh session error: %s", e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2.0, self._cfg.reconnect_max_sec)

    async def _session_work(self, clients: Sequence[Any], broker_hosts: Sequence[str]) -> None:
        """Pump queue, periodic status, JWT refresh (reconnect) until stop or JWT window."""
        monotonic = time.monotonic
        last_status = monotonic()
        last_connect = monotonic()
        jwt_window = max(1.0, float(self._cfg.jwt_ttl_sec) * 0.8)
        si = int(self._ctx.status_interval)

        while not self._stop.is_set():
            now = monotonic()
            time_to_status = float("inf")
            if si > 0:
                time_to_status = max(0.0, float(si) - (now - last_status))
            time_to_jwt = max(0.01, jwt_window - (now - last_connect))
            timeout = min(0.5, time_to_status, time_to_jwt)

            try:
                batch = await asyncio.wait_for(self._queue.get(), timeout=timeout)
            except asyncio.TimeoutError:
                batch = None

            if self._stop.is_set():
                return

            now = monotonic()
            if batch is not None:
                for topic, payload in batch:
                    if self._stop.is_set():
                        return
                    for c, broker_host in zip(clients, broker_hosts, strict=True):
                        try:
                            detail = _letsmesh_packet_log_detail(payload)
                            self._log.info(
                                "LetsMesh MQTT packets publish broker=%s topic=%s %d bytes %s",
                                broker_host,
                                topic,
                                len(payload),
                                detail,
                            )
                            await c.publish(topic, payload, qos=self._cfg.qos)
                        except Exception as e:
                            self._log.debug("publish failed: %s", e)

            if self._stop.is_set():
                return

            now = monotonic()
            if now - last_connect >= jwt_window:
                return

            if si > 0 and now - last_status >= float(si):
                await self._publish_status_all(clients, broker_hosts, state="online")
                last_status = monotonic()
