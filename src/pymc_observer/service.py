"""Long-running observer: mesh node + packet logging."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from pymc_core.node.node import MeshNode
from pymc_core.protocol import LocalIdentity

from pymc_observer.config import ConfigError, default_config_path, load_config_path, mesh_node_config_dict
from pymc_observer.formatting import format_observed_packet
from pymc_observer.radio import build_sx1262_radio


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
    identity = LocalIdentity()
    mesh_cfg = mesh_node_config_dict(app)
    node = MeshNode(radio=radio, local_identity=identity, config=mesh_cfg, logger=log)

    async def on_raw(pkt, raw: bytes) -> None:
        log.info("%s", format_observed_packet(pkt, raw))

    node.dispatcher.set_raw_packet_callback(on_raw)
    log.info("Starting mesh observer (Ctrl+C to stop)")
    await node.start()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="mc-observer-serve",
        description="Listen on LoRa and log observed mesh packets.",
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
