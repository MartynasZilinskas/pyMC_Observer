"""Observer module protocol."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from pymc_observer.events import PacketEvent


@runtime_checkable
class ObserverModule(Protocol):
    async def start(self) -> None:
        """Connect / subscribe before packets flow."""

    async def handle_packet(self, event: PacketEvent) -> None:
        """Handle one observed packet."""

    async def aclose(self) -> None:
        """Release resources (best-effort)."""
