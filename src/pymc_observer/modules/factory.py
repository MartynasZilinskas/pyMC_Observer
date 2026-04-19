"""Construct enabled observer modules from :class:`AppConfig`."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from pymc_core.node.node import MeshNode
from pymc_core.protocol import LocalIdentity

from pymc_observer import __version__ as observer_version
from pymc_observer.config import (
    AppConfig,
    LetsmeshModuleConfig,
    LoggingModuleConfig,
    RepeaterTelemetryMqttModuleConfig,
)
from pymc_observer.letsmesh_node_info import build_letsmesh_publish_context
from pymc_observer.modules.base import ObserverModule
from pymc_observer.modules.letsmesh import LetsmeshRelayModule
from pymc_observer.modules.logging_output import LoggingOutputModule
from pymc_observer.modules.repeater_telemetry_mqtt import RepeaterTelemetryMqttModule

ConcreteModule = LoggingOutputModule | LetsmeshRelayModule | RepeaterTelemetryMqttModule


def build_observer_modules(
    app: AppConfig,
    log: logging.Logger,
    *,
    identity: LocalIdentity,
    stats_provider: Callable[[], dict[str, Any]] | None = None,
    mesh_node: MeshNode | None = None,
    mesh_started: asyncio.Event | None = None,
) -> list[ObserverModule]:
    """Return enabled modules in config order."""
    pub_hex = identity.get_public_key().hex().upper()
    iata = (app.node.iata or "").upper()
    out: list[ConcreteModule] = []
    for spec in app.service.modules:
        if isinstance(spec, LoggingModuleConfig):
            if spec.enabled:
                out.append(LoggingOutputModule(spec, log))
        elif isinstance(spec, LetsmeshModuleConfig):
            if spec.enabled:
                ctx = build_letsmesh_publish_context(app, spec, app_version=observer_version)
                out.append(
                    LetsmeshRelayModule(
                        spec,
                        log,
                        identity=identity,
                        iata=iata,
                        public_key_hex=pub_hex,
                        node_name=app.node.name,
                        publish_context=ctx,
                        stats_provider=stats_provider,
                    )
                )
        elif isinstance(spec, RepeaterTelemetryMqttModuleConfig):
            if spec.enabled:
                if mesh_node is None:
                    raise RuntimeError("mesh_node is required for repeater_telemetry_mqtt")
                out.append(
                    RepeaterTelemetryMqttModule(
                        spec,
                        log,
                        mesh_node=mesh_node,
                        app=app,
                        observer_public_key_hex=pub_hex,
                        mesh_started=mesh_started,
                    )
                )
    return out
