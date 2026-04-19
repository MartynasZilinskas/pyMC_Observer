"""Construct enabled observer modules from :class:`AppConfig`."""

from __future__ import annotations

import logging

from pymc_core.protocol import LocalIdentity

from pymc_observer.config import AppConfig, LoggingModuleConfig, LetsmeshModuleConfig
from pymc_observer.modules.base import ObserverModule
from pymc_observer.modules.logging_output import LoggingOutputModule
from pymc_observer.modules.letsmesh import LetsmeshRelayModule

ConcreteModule = LoggingOutputModule | LetsmeshRelayModule


def build_observer_modules(
    app: AppConfig,
    log: logging.Logger,
    *,
    identity: LocalIdentity,
) -> list[ObserverModule]:
    """Return enabled modules in config order."""
    pub_hex = identity.get_public_key().hex()
    iata = (app.node.iata or "").upper()
    out: list[ConcreteModule] = []
    for spec in app.service.modules:
        if isinstance(spec, LoggingModuleConfig):
            if spec.enabled:
                out.append(LoggingOutputModule(spec, log))
        elif isinstance(spec, LetsmeshModuleConfig):
            if spec.enabled:
                out.append(
                    LetsmeshRelayModule(
                        spec,
                        log,
                        identity=identity,
                        iata=iata,
                        public_key_hex=pub_hex,
                        node_name=app.node.name,
                    )
                )
    return out
