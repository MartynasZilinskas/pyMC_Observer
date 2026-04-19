"""RepeaterTelemetryMqttModule topic, payload, and sweep lifecycle."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from pymc_observer.config import (
    AppConfig,
    NodeConfig,
    RadioConfig,
    RepeaterConfig,
    RepeaterCredentials,
    RepeaterTelemetryMqttModuleConfig,
    ServiceConfig,
)
from pymc_observer.modules.repeater_telemetry_mqtt import RepeaterTelemetryMqttModule


def _pk() -> str:
    return "ab" * 32


def _app() -> AppConfig:
    return AppConfig(
        node=NodeConfig(name="n"),
        radio=RadioConfig(),
        service=ServiceConfig(modules=[]),
        repeaters=[
            RepeaterConfig(
                enabled=True,
                alias="r1",
                public_key=_pk(),
                path=[],
                credentials=RepeaterCredentials(guest_key_present=True, guest="x"),
            )
        ],
    )


def test_repeater_telemetry_topic_and_payload() -> None:
    published: list[tuple[str, bytes]] = []

    async def main() -> None:
        cfg = RepeaterTelemetryMqttModuleConfig(
            enabled=True,
            host="broker.local",
            port=1883,
            username="u",
            password="p",
            cron="*/5 * * * *",
            jitter_max_sec=0.0,
            run_on_start=True,
        )
        log = MagicMock()
        log.getChild = MagicMock(return_value=log)

        mesh_node = MagicMock()
        app = _app()

        class _PubCM:
            async def __aenter__(self) -> MagicMock:
                c = MagicMock()
                c.publish = AsyncMock(side_effect=lambda t, p, qos=0: published.append((t, p)))
                return c

            async def __aexit__(self, *a: object) -> None:
                return None

        fake_aiomqtt = MagicMock()
        fake_aiomqtt.Client = lambda *a, **k: _PubCM()

        obs_pk = "cd" * 32

        async def fake_fetch(node: object, rep: RepeaterConfig, *, log: object) -> dict:
            return {
                "alias": rep.alias,
                "public_key": rep.public_key.upper(),
                "login": {"success": True},
                "protocol": {"success": True},
                "stats": {"batt_milli_volts": 4200},
                "logout": {},
            }

        mesh_started = asyncio.Event()
        mesh_started.set()

        mod = RepeaterTelemetryMqttModule(
            cfg,
            log,
            mesh_node=mesh_node,
            app=app,
            observer_public_key_hex=obs_pk,
            mesh_started=mesh_started,
        )

        assert mod._topic == f"meshcore/{obs_pk.upper()}/repeater_status"

        real_sleep = RepeaterTelemetryMqttModule._sleep_interruptible

        async def fake_sleep_interruptible(self: RepeaterTelemetryMqttModule, seconds: float) -> None:
            if seconds > 60.0:
                self._stop.set()
                return
            await real_sleep(self, seconds)

        with (
            patch("pymc_observer.modules.repeater_telemetry_mqtt._require_aiomqtt", return_value=fake_aiomqtt),
            patch(
                "pymc_observer.modules.repeater_telemetry_mqtt.fetch_repeater_status_for_contact",
                side_effect=fake_fetch,
            ),
            patch(
                "pymc_observer.modules.repeater_telemetry_mqtt.ensure_meshcore_stats_parser",
                MagicMock(),
            ),
            patch.object(RepeaterTelemetryMqttModule, "_sleep_interruptible", fake_sleep_interruptible),
        ):
            await mod.start()
            await asyncio.sleep(0.15)
            await mod.aclose()

    asyncio.run(main())

    assert len(published) >= 1
    topic, payload_b = published[0]
    obs_pk = "cd" * 32
    assert topic == f"meshcore/{obs_pk.upper()}/repeater_status"
    data = json.loads(payload_b.decode())
    assert data["ok"] is True
    assert data["repeater_alias"] == "r1"
    assert data["repeater_public_key"] == _pk().upper()
    assert data["status"]["batt_milli_volts"] == 4200


def test_repeater_telemetry_jitter_calls_sleep() -> None:
    jitter_sleeps: list[float] = []

    async def main() -> None:
        cfg = RepeaterTelemetryMqttModuleConfig(
            enabled=True,
            host="broker.local",
            port=1883,
            username="",
            password="",
            cron="*/5 * * * *",
            jitter_max_sec=3.0,
            run_on_start=True,
        )
        log = MagicMock()
        log.getChild = MagicMock(return_value=log)
        mesh_node = MagicMock()
        app = _app()

        class _PubCM:
            async def __aenter__(self) -> MagicMock:
                c = MagicMock()
                c.publish = AsyncMock()
                return c

            async def __aexit__(self, *a: object) -> None:
                return None

        fake_aiomqtt = MagicMock()
        fake_aiomqtt.Client = lambda *a, **k: _PubCM()

        async def fake_fetch(node: object, rep: RepeaterConfig, *, log: object) -> dict:
            return {
                "alias": rep.alias,
                "public_key": rep.public_key.upper(),
                "login": {},
                "protocol": {},
                "stats": {"batt_milli_volts": 1},
                "logout": {},
            }

        mesh_started = asyncio.Event()
        mesh_started.set()
        mod = RepeaterTelemetryMqttModule(
            cfg,
            log,
            mesh_node=mesh_node,
            app=app,
            observer_public_key_hex=_pk(),
            mesh_started=mesh_started,
        )

        real_sleep = RepeaterTelemetryMqttModule._sleep_interruptible

        async def fake_sleep_interruptible(self: RepeaterTelemetryMqttModule, seconds: float) -> None:
            jitter_sleeps.append(seconds)
            if seconds > 60.0:
                self._stop.set()
                return
            await real_sleep(self, seconds)

        with (
            patch("pymc_observer.modules.repeater_telemetry_mqtt._require_aiomqtt", return_value=fake_aiomqtt),
            patch(
                "pymc_observer.modules.repeater_telemetry_mqtt.fetch_repeater_status_for_contact",
                side_effect=fake_fetch,
            ),
            patch(
                "pymc_observer.modules.repeater_telemetry_mqtt.ensure_meshcore_stats_parser",
                MagicMock(),
            ),
            patch.object(RepeaterTelemetryMqttModule, "_sleep_interruptible", fake_sleep_interruptible),
            patch("pymc_observer.modules.repeater_telemetry_mqtt.random.uniform", return_value=1.25),
        ):
            await mod.start()
            await asyncio.sleep(0.15)
            await mod.aclose()

    asyncio.run(main())

    assert 1.25 in jitter_sleeps


def test_repeater_telemetry_home_assistant_discovery() -> None:
    published: list[tuple[str, bytes, dict[str, object]]] = []

    async def main() -> None:
        cfg = RepeaterTelemetryMqttModuleConfig(
            enabled=True,
            host="broker.local",
            port=1883,
            username="u",
            password="p",
            cron="*/5 * * * *",
            run_on_start=True,
            home_assistant_discovery=True,
            home_assistant_discovery_prefix="ha",
        )
        log = MagicMock()
        log.getChild = MagicMock(return_value=log)
        mesh_node = MagicMock()
        app = _app()

        class _PubCM:
            async def __aenter__(self) -> MagicMock:
                c = MagicMock()
                c.publish = AsyncMock(
                    side_effect=lambda t, p, **k: published.append((t, p, dict(k)))
                )
                return c

            async def __aexit__(self, *a: object) -> None:
                return None

        fake_aiomqtt = MagicMock()
        fake_aiomqtt.Client = lambda *a, **k: _PubCM()

        async def fake_fetch(node: object, rep: RepeaterConfig, *, log: object) -> dict:
            return {
                "alias": rep.alias,
                "public_key": rep.public_key.upper(),
                "login": {"success": True},
                "protocol": {"success": True},
                "stats": {"batt_milli_volts": 4200, "n_packets_recv": 12, "n_packets_sent": 7},
                "logout": {},
            }

        mesh_started = asyncio.Event()
        mesh_started.set()
        mod = RepeaterTelemetryMqttModule(
            cfg,
            log,
            mesh_node=mesh_node,
            app=app,
            observer_public_key_hex=_pk(),
            mesh_started=mesh_started,
        )

        real_sleep = RepeaterTelemetryMqttModule._sleep_interruptible

        async def fake_sleep_interruptible(self: RepeaterTelemetryMqttModule, seconds: float) -> None:
            if seconds > 60.0:
                self._stop.set()
                return
            await real_sleep(self, seconds)

        with (
            patch("pymc_observer.modules.repeater_telemetry_mqtt._require_aiomqtt", return_value=fake_aiomqtt),
            patch(
                "pymc_observer.modules.repeater_telemetry_mqtt.fetch_repeater_status_for_contact",
                side_effect=fake_fetch,
            ),
            patch(
                "pymc_observer.modules.repeater_telemetry_mqtt.ensure_meshcore_stats_parser",
                MagicMock(),
            ),
            patch.object(RepeaterTelemetryMqttModule, "_sleep_interruptible", fake_sleep_interruptible),
        ):
            await mod.start()
            await asyncio.sleep(0.15)
            await mod.aclose()

    asyncio.run(main())

    discovery = [(topic, body, kw) for topic, body, kw in published if topic.startswith("ha/")]
    assert discovery
    assert any(topic.endswith("/binary_sensor/repeater_" + _pk() + "_online/config") for topic, _, _ in discovery)
    online_topic, online_body, online_kwargs = next(
        item
        for item in discovery
        if item[0].endswith(f"/binary_sensor/repeater_{_pk()}_online/config")
    )
    assert online_topic == f"ha/binary_sensor/repeater_{_pk()}_online/config"
    assert online_kwargs["retain"] is True
    online_cfg = json.loads(online_body.decode())
    assert online_cfg["state_topic"] == f"meshcore/{_pk().upper()}/repeater_status"
    assert online_cfg["device"]["name"] == "r1"
    assert online_cfg["default_entity_id"] == f"binary_sensor.repeater_{_pk()}_online"

    state_msgs = [(topic, body, kw) for topic, body, kw in published if topic.startswith("meshcore/")]
    assert state_msgs
