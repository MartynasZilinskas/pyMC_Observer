"""Long-running observer: mesh node + pluggable packet modules."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path
from typing import Any

from pymc_core.node.node import MeshNode

from pymc_observer.config import (
    ConfigError,
    RepeaterTelemetryMqttModuleConfig,
    default_config_path,
    load_config_path,
    mesh_node_config_dict,
)
from pymc_observer.events import build_packet_event
from pymc_observer.identity_store import load_or_create_local_identity, resolve_identity_path
from pymc_observer.modules.factory import build_observer_modules
from pymc_observer.radio import build_sx1262_radio
from pymc_observer.repeater_status import build_repeater_contact_book


class _ObserverPacketStats:
    __slots__ = ("_t0", "_rx")

    def __init__(self) -> None:
        self._t0 = time.time()
        self._rx = 0

    def bump_rx(self) -> None:
        self._rx += 1

    def live(self) -> dict[str, Any]:
        return {
            "uptime_secs": int(time.time() - self._t0),
            "packets_sent": 0,
            "packets_received": self._rx,
        }


def _setup_logging(level: str) -> None:
    lvl = getattr(logging, level.upper(), None)
    if not isinstance(lvl, int):
        lvl = logging.INFO
    logging.basicConfig(
        level=lvl,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


async def _run(config_path: Path) -> None:
    app = load_config_path(config_path)
    _setup_logging(app.service.log_level)
    log = logging.getLogger("pymc_observer.serve")

    radio = build_sx1262_radio(app.radio)
    identity = load_or_create_local_identity(resolve_identity_path(app))
    origin_id = identity.get_public_key().hex()
    log.info("Observer public key (hex): %s", origin_id)
    mesh_cfg = mesh_node_config_dict(app)
    contacts = None
    if any(isinstance(m, RepeaterTelemetryMqttModuleConfig) and m.enabled for m in app.service.modules):
        contacts = build_repeater_contact_book(app)
    node = MeshNode(
        radio=radio,
        local_identity=identity,
        config=mesh_cfg,
        contacts=contacts,
        logger=log,
    )

    stats = _ObserverPacketStats()
    mesh_started = asyncio.Event()

    modules = build_observer_modules(
        app,
        log,
        identity=identity,
        stats_provider=stats.live,
        mesh_node=node,
        mesh_started=mesh_started,
    )

    async def on_raw(pkt, raw: bytes) -> None:
        stats.bump_rx()
        event = build_packet_event(
            pkt,
            raw,
            origin=app.node.name,
            origin_id=origin_id,
        )
        for mod in modules:
            try:
                await mod.handle_packet(event)
            except Exception:
                log.exception("observer module failed: %s", type(mod).__name__)

    node.dispatcher.set_raw_packet_callback(on_raw)

    async def _mesh_forever() -> None:
        mesh_started.set()
        await node.dispatcher.run_forever()

    log.info("Starting mesh observer (Ctrl+C to stop)")
    mesh_task = asyncio.create_task(_mesh_forever(), name="pymc_observer_mesh")
    await mesh_started.wait()
    for mod in modules:
        await mod.start()
    try:
        await mesh_task
    finally:
        for mod in reversed(modules):
            try:
                await mod.aclose()
            except Exception:
                log.exception("observer module shutdown failed: %s", type(mod).__name__)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="mc-observer-serve",
        description="Listen on LoRa and dispatch observed mesh packets to modules.",
    )
    parser.add_argument(
        "--config",
        "-c",
        type=Path,
        default=None,
        help="Path to JSON config (default: MC_OBSERVER_CONFIG or ./config.json)",
    )
    args = parser.parse_args()
    path = args.config or default_config_path()
    if not path.is_file():
        print(f"Config not found: {path}", file=sys.stderr)
        sys.exit(1)
    try:
        asyncio.run(_run(path))
    except KeyboardInterrupt:
        print("", file=sys.stderr)
    except ConfigError as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        sys.exit(3)
