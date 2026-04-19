"""Log observed packets as ``OBS ...`` lines (same shape as pre-module service)."""

from __future__ import annotations

import logging

from pymc_observer.config import LoggingModuleConfig
from pymc_observer.events import PacketEvent
from pymc_observer.formatting import format_packet_event_line


class LoggingOutputModule:
    def __init__(self, cfg: LoggingModuleConfig, log: logging.Logger) -> None:
        self._cfg = cfg
        self._log = log

    async def start(self) -> None:
        return None

    async def handle_packet(self, event: PacketEvent) -> None:
        self._log.info("%s", format_packet_event_line(event))

    async def aclose(self) -> None:
        return None
