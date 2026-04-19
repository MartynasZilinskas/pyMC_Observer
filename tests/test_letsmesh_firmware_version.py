"""LetsMesh status ``firmware_version`` resolution."""

from __future__ import annotations

from pymc_observer.config import AppConfig, LetsmeshModuleConfig, NodeConfig, RadioConfig, ServiceConfig
from pymc_observer.letsmesh_node_info import build_letsmesh_publish_context, resolve_letsmesh_firmware_version


def test_resolve_override_wins() -> None:
    assert resolve_letsmesh_firmware_version(app_version="0.1.0", override="  2.5.0  ") == "2.5.0"


def test_resolve_default_contains_observer_and_core() -> None:
    s = resolve_letsmesh_firmware_version(app_version="0.1.0", override=None)
    assert s.startswith("0.1.0 pymc-core-")
    assert len(s) > len("0.1.0 pymc-core-")


def test_build_context_firmware_from_config() -> None:
    lm = LetsmeshModuleConfig(enabled=True, firmware_version="1.9.0")
    app = AppConfig(
        node=NodeConfig(iata="LAX"),
        radio=RadioConfig(),
        service=ServiceConfig(modules=[]),
        repeaters=[],
    )
    ctx = build_letsmesh_publish_context(app, lm, app_version="0.0.0")
    assert ctx.firmware_version == "1.9.0"
    assert ctx.app_version == "0.0.0"
