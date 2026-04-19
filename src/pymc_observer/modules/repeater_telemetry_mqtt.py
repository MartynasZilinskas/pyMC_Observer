"""Poll repeaters on a cron schedule and publish GET_STATUS results over TCP MQTT."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import ssl
from datetime import datetime, timezone, tzinfo
from typing import Any

from pymc_core.node.node import MeshNode

from pymc_observer.config import AppConfig, RepeaterConfig, RepeaterTelemetryMqttModuleConfig
from pymc_observer.events import PacketEvent
from pymc_observer.repeater_status import (
    RepeaterStatusError,
    ensure_meshcore_stats_parser,
    fetch_repeater_status_for_contact,
)


def _require_aiomqtt() -> Any:
    try:
        import aiomqtt
    except ImportError as e:  # pragma: no cover
        raise RuntimeError(
            "repeater_telemetry_mqtt requires optional dependencies. Install with:\n"
            "  uv sync --extra repeater_telemetry\n"
            "or: pip install 'pymc-observer[repeater_telemetry]'"
        ) from e
    return aiomqtt


class RepeaterTelemetryMqttModule:
    """Cron-driven repeater status polling and MQTT JSON publish (one topic per observer)."""

    def __init__(
        self,
        cfg: RepeaterTelemetryMqttModuleConfig,
        log: logging.Logger,
        *,
        mesh_node: MeshNode,
        app: AppConfig,
        observer_public_key_hex: str,
        mesh_started: asyncio.Event | None = None,
    ) -> None:
        self._cfg = cfg
        self._log = log.getChild("repeater_telemetry_mqtt")
        self._mesh_node = mesh_node
        self._app = app
        self._pub_hex = observer_public_key_hex.strip().upper()
        self._topic = f"meshcore/{self._pub_hex}/repeater_status"
        self._mesh_started = mesh_started
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    @staticmethod
    def _entity_key(rep: RepeaterConfig) -> str:
        return f"repeater_{rep.public_key.strip().lower()}"

    def _entity_id(self, component: str, rep: RepeaterConfig, suffix: str) -> str:
        return f"{component}.{self._entity_key(rep)}_{suffix}"

    def _discovery_object_id(self, rep: RepeaterConfig, suffix: str) -> str:
        return f"{self._entity_key(rep)}_{suffix}"

    def _discovery_topic(self, component: str, rep: RepeaterConfig, suffix: str) -> str:
        prefix = self._cfg.home_assistant_discovery_prefix.strip("/")
        object_id = self._discovery_object_id(rep, suffix)
        return f"{prefix}/{component}/{object_id}/config"

    def _device_payload(self, rep: RepeaterConfig) -> dict[str, Any]:
        return {
            "identifiers": [f"pymc_observer_repeater_{rep.public_key.strip().upper()}"],
            "name": rep.alias,
            "manufacturer": "MeshCore",
            "model": "Repeater",
        }

    @staticmethod
    def _json_template_for_repeater(rep: RepeaterConfig) -> str:
        return f"value_json.repeater_public_key == '{rep.public_key.strip().upper()}'"

    def _retain_current_template(
        self,
        component: str,
        rep: RepeaterConfig,
        suffix: str,
        *,
        match_expr: str,
        state_expr: str,
    ) -> str:
        entity_id = self._entity_id(component, rep, suffix)
        return (
            "{% if "
            + match_expr
            + " %}\n  "
            + state_expr
            + "\n{% else %}\n  {{ states('"
            + entity_id
            + "') }}\n{% endif %}"
        )

    def _discovery_messages_for_repeater(self, rep: RepeaterConfig) -> list[tuple[str, dict[str, Any]]]:
        match_pk = self._json_template_for_repeater(rep)
        device = self._device_payload(rep)
        base: dict[str, Any] = {
            "state_topic": self._topic,
            "device": device,
        }
        pk_upper = rep.public_key.strip().upper()
        msgs: list[tuple[str, dict[str, Any]]] = []

        msgs.append(
            (
                self._discovery_topic("binary_sensor", rep, "online"),
                {
                    **base,
                    "name": f"{rep.alias} Online",
                    "unique_id": f"pymc_observer_{pk_upper}_online",
                    "default_entity_id": self._entity_id("binary_sensor", rep, "online"),
                    "payload_on": "ON",
                    "payload_off": "OFF",
                    "device_class": "connectivity",
                    "value_template": (
                        "{% if "
                        + match_pk
                        + " %}\n  {{ 'ON' if value_json.ok else 'OFF' }}\n{% else %}\n  {{ 'ON' if is_state('"
                        + self._entity_id("binary_sensor", rep, "online")
                        + "', 'on') else 'OFF' }}\n{% endif %}"
                    ),
                },
            )
        )

        sensor_specs = [
            (
                "last_seen",
                f"{rep.alias} Last Seen",
                {
                    "device_class": "timestamp",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "last_seen",
                        match_expr=match_pk,
                        state_expr="{{ value_json.received_at }}",
                    ),
                },
            ),
            (
                "battery_voltage",
                f"{rep.alias} Battery Voltage",
                {
                    "unit_of_measurement": "V",
                    "device_class": "voltage",
                    "state_class": "measurement",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "battery_voltage",
                        match_expr=f"{match_pk} and value_json.ok and value_json.status is defined",
                        state_expr="{{ (value_json.status.batt_milli_volts | float(0) / 1000) | round(3) }}",
                    ),
                },
            ),
            (
                "tx_queue_length",
                f"{rep.alias} TX Queue Length",
                {
                    "icon": "mdi:format-list-numbered",
                    "state_class": "measurement",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "tx_queue_length",
                        match_expr=f"{match_pk} and value_json.ok and value_json.status is defined",
                        state_expr="{{ value_json.status.curr_tx_queue_len }}",
                    ),
                },
            ),
            (
                "last_rssi",
                f"{rep.alias} Last RSSI",
                {
                    "unit_of_measurement": "dBm",
                    "device_class": "signal_strength",
                    "state_class": "measurement",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "last_rssi",
                        match_expr=f"{match_pk} and value_json.ok and value_json.status is defined",
                        state_expr="{{ value_json.status.last_rssi }}",
                    ),
                },
            ),
            (
                "last_snr",
                f"{rep.alias} Last SNR",
                {
                    "unit_of_measurement": "dB",
                    "icon": "mdi:signal",
                    "state_class": "measurement",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "last_snr",
                        match_expr=f"{match_pk} and value_json.ok and value_json.status is defined",
                        state_expr="{{ value_json.status.last_snr }}",
                    ),
                },
            ),
            (
                "packets_received",
                f"{rep.alias} Packets Received",
                {
                    "icon": "mdi:arrow-down-bold",
                    "state_class": "total_increasing",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "packets_received",
                        match_expr=f"{match_pk} and value_json.ok and value_json.status is defined",
                        state_expr="{{ value_json.status.n_packets_recv }}",
                    ),
                },
            ),
            (
                "packets_sent",
                f"{rep.alias} Packets Sent",
                {
                    "icon": "mdi:arrow-up-bold",
                    "state_class": "total_increasing",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "packets_sent",
                        match_expr=f"{match_pk} and value_json.ok and value_json.status is defined",
                        state_expr="{{ value_json.status.n_packets_sent }}",
                    ),
                },
            ),
            (
                "uptime",
                f"{rep.alias} Uptime",
                {
                    "unit_of_measurement": "s",
                    "device_class": "duration",
                    "state_class": "total_increasing",
                    "icon": "mdi:timer-outline",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "uptime",
                        match_expr=f"{match_pk} and value_json.ok and value_json.status is defined",
                        state_expr="{{ value_json.status.total_up_time_secs }}",
                    ),
                },
            ),
            (
                "receive_errors",
                f"{rep.alias} Receive Errors",
                {
                    "entity_category": "diagnostic",
                    "icon": "mdi:alert-circle-outline",
                    "state_class": "total_increasing",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "receive_errors",
                        match_expr=f"{match_pk} and value_json.ok and value_json.status is defined",
                        state_expr="{{ value_json.status.n_recv_errors }}",
                    ),
                },
            ),
            (
                "last_error",
                f"{rep.alias} Last Error",
                {
                    "entity_category": "diagnostic",
                    "icon": "mdi:message-alert-outline",
                    "value_template": self._retain_current_template(
                        "sensor",
                        rep,
                        "last_error",
                        match_expr=match_pk,
                        state_expr="{% if value_json.ok %}OK{% else %}{{ value_json.error | default('unknown error') }}{% endif %}",
                    ),
                },
            ),
        ]

        for suffix, name, extra in sensor_specs:
            payload = {
                **base,
                "name": name,
                "unique_id": f"pymc_observer_{pk_upper}_{suffix}",
                "default_entity_id": self._entity_id("sensor", rep, suffix),
                **extra,
            }
            msgs.append((self._discovery_topic("sensor", rep, suffix), payload))
        return msgs

    async def _publish_home_assistant_discovery(self, client: Any) -> None:
        if not self._cfg.home_assistant_discovery:
            return
        for rep in self._enabled_repeaters():
            for topic, payload in self._discovery_messages_for_repeater(rep):
                body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
                await client.publish(topic, body, qos=self._cfg.qos, retain=True)
        self._log.info(
            "Published Home Assistant discovery for %d repeater(s) under prefix=%s",
            len(self._enabled_repeaters()),
            self._cfg.home_assistant_discovery_prefix,
        )

    def _tzinfo(self) -> tzinfo:
        if self._cfg.timezone:
            from zoneinfo import ZoneInfo

            return ZoneInfo(self._cfg.timezone)
        return timezone.utc

    def _seconds_until_next_cron(self) -> float:
        from croniter import croniter

        tz = self._tzinfo()
        now = datetime.now(tz)
        itr = croniter(self._cfg.cron, now)
        next_dt = itr.get_next(datetime)
        if next_dt.tzinfo is None and now.tzinfo is not None:
            next_dt = next_dt.replace(tzinfo=now.tzinfo)
        delta = (next_dt - now).total_seconds()
        return max(0.05, delta)

    async def _sleep_interruptible(self, seconds: float) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.0, seconds)
        while not self._stop.is_set():
            rem = deadline - loop.time()
            if rem <= 0:
                return
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=min(0.5, rem))
                return
            except asyncio.TimeoutError:
                pass

    def _client_cm(self, aiomqtt: Any) -> Any:
        tls_ctx = ssl.create_default_context() if self._cfg.use_tls else None
        u = self._cfg.username
        p = self._cfg.password
        return aiomqtt.Client(
            self._cfg.host,
            self._cfg.port,
            username=u if u else None,
            password=p if p else None,
            identifier=self._cfg.client_id,
            keepalive=self._cfg.keepalive,
            tls_context=tls_ctx,
        )

    def _enabled_repeaters(self) -> list[RepeaterConfig]:
        return [r for r in self._app.repeaters if r.enabled]

    def _payload_ok(self, result: dict[str, Any], rep: RepeaterConfig) -> dict[str, Any]:
        ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        return {
            "received_at": ts,
            "repeater_public_key": str(result.get("public_key", "")).upper(),
            "repeater_alias": rep.alias,
            "ok": True,
            "status": result.get("stats"),
            "login": result.get("login"),
            "protocol": result.get("protocol"),
        }

    def _payload_err(
        self,
        rep: RepeaterConfig,
        err: BaseException,
        login: Any,
        proto: Any,
    ) -> dict[str, Any]:
        ts = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        out: dict[str, Any] = {
            "received_at": ts,
            "repeater_public_key": rep.public_key.strip().upper(),
            "repeater_alias": rep.alias,
            "ok": False,
            "error": str(err),
        }
        if login is not None:
            out["login"] = login
        if proto is not None:
            out["protocol"] = proto
        return out

    async def _one_sweep(self, client: Any) -> None:
        log = self._log
        for rep in self._enabled_repeaters():
            if self._stop.is_set():
                return
            login: Any = None
            proto: Any = None
            try:
                result = await fetch_repeater_status_for_contact(self._mesh_node, rep, log=log)
                payload = self._payload_ok(result, rep)
            except RepeaterStatusError as e:
                log.info("repeater status failed %s: %s", rep.alias, e)
                payload = self._payload_err(rep, e, login, proto)
            except Exception as e:
                log.exception("repeater status unexpected error %s", rep.alias)
                payload = self._payload_err(rep, e, login, proto)

            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            try:
                await client.publish(self._topic, body, qos=self._cfg.qos)
                log.debug(
                    "repeater telemetry publish topic=%s alias=%s ok=%s",
                    self._topic,
                    rep.alias,
                    payload.get("ok"),
                )
            except Exception as e:
                log.warning("MQTT publish failed: %s", e)
            if self._cfg.jitter_max_sec > 0 and not self._stop.is_set():
                j = random.uniform(0.0, self._cfg.jitter_max_sec)
                await self._sleep_interruptible(j)

    async def _run_loop(self, aiomqtt: Any) -> None:
        if self._mesh_started is not None:
            await self._mesh_started.wait()
        ensure_meshcore_stats_parser(self._mesh_node)
        backoff = self._cfg.reconnect_min_sec
        first = True
        while not self._stop.is_set():
            try:
                async with self._client_cm(aiomqtt) as client:
                    backoff = self._cfg.reconnect_min_sec
                    self._log.info(
                        "Repeater telemetry MQTT connected to %s:%s topic=%s",
                        self._cfg.host,
                        self._cfg.port,
                        self._topic,
                    )
                    await self._publish_home_assistant_discovery(client)
                    while not self._stop.is_set():
                        if not (first and self._cfg.run_on_start):
                            delay = self._seconds_until_next_cron()
                            await self._sleep_interruptible(delay)
                        first = False
                        if self._stop.is_set():
                            break
                        await self._one_sweep(client)
            except asyncio.CancelledError:
                break
            except Exception as e:
                if self._stop.is_set():
                    break
                self._log.warning("Repeater telemetry MQTT session error: %s", e)
                await self._sleep_interruptible(backoff)
                backoff = min(backoff * 2.0, self._cfg.reconnect_max_sec)

    async def start(self) -> None:
        aiomqtt = _require_aiomqtt()
        self._task = asyncio.create_task(
            self._run_loop(aiomqtt),
            name="pymc_observer_repeater_telemetry_mqtt",
        )

    async def handle_packet(self, event: PacketEvent) -> None:
        return

    async def aclose(self) -> None:
        self._stop.set()
        t = self._task
        self._task = None
        if t is not None:
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass
            except Exception:
                self._log.exception("repeater telemetry mqtt task shutdown failed")
