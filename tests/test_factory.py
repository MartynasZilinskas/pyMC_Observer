"""Module factory wiring."""

from __future__ import annotations

from unittest.mock import MagicMock

from pymc_core.protocol import LocalIdentity

from pymc_observer.config import (
    AppConfig,
    LetsmeshModuleConfig,
    LoggingModuleConfig,
    NodeConfig,
    RadioConfig,
    ServiceConfig,
)
from pymc_observer.modules.factory import build_observer_modules
from pymc_observer.modules.letsmesh import LetsmeshRelayModule
from pymc_observer.modules.logging_output import LoggingOutputModule


def test_build_observer_modules_respects_enabled():
    app = AppConfig(
        node=NodeConfig(name="n", iata="LAX"),
        radio=RadioConfig(),
        service=ServiceConfig(
            log_level="INFO",
            modules=[
                LoggingModuleConfig(enabled=False),
                LetsmeshModuleConfig(enabled=True),
            ],
        ),
        repeaters=[],
    )
    log = MagicMock()
    mods = build_observer_modules(app, log, identity=LocalIdentity())
    assert len(mods) == 1
    assert isinstance(mods[0], LetsmeshRelayModule)


def test_build_observer_modules_logging_only():
    app = AppConfig(
        node=NodeConfig(),
        radio=RadioConfig(),
        service=ServiceConfig(
            log_level="INFO",
            modules=[LoggingModuleConfig(enabled=True)],
        ),
        repeaters=[],
    )
    log = MagicMock()
    mods = build_observer_modules(app, log, identity=LocalIdentity())
    assert len(mods) == 1
    assert isinstance(mods[0], LoggingOutputModule)
