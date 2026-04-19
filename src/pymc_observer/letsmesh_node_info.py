"""LetsMesh publish context derived from :class:`AppConfig` (repeater ``get_node_info`` analogue)."""

from __future__ import annotations

from dataclasses import dataclass

from pymc_observer.config import AppConfig, LetsmeshModuleConfig, RadioConfig


def resolve_letsmesh_firmware_version(*, app_version: str, override: str | None) -> str:
    """Value for MQTT status ``firmware_version`` (LetsMesh UIs often expect a semver-like label).

    If ``override`` is set in config, it is sent verbatim (use your MeshCore companion / repeater
    version string when the map should match those nodes). Otherwise default to ``{app_version}``
    plus the installed ``pymc-core`` distribution version so the field is never a bare unknown.
    """
    if override is not None and (s := override.strip()):
        return s
    try:
        from importlib.metadata import version as pkg_version

        core_ver = pkg_version("pymc-core")
    except Exception:
        core_ver = "?"
    return f"{app_version} pymc-core-{core_ver}"


def _radio_config_string(radio: RadioConfig) -> str:
    """``freq_mhz,bw_khz,sf,cr`` matching pyMC_Repeater ``get_node_info``."""
    freq_hz = radio.frequency if radio.frequency is not None else 0
    bw_hz = radio.bandwidth if radio.bandwidth is not None else 0
    sf = radio.spreading_factor if radio.spreading_factor is not None else 7
    cr = radio.coding_rate if radio.coding_rate is not None else 5
    return f"{freq_hz / 1_000_000},{bw_hz / 1_000},{sf},{cr}"


@dataclass(frozen=True)
class LetsmeshPublishContext:
    """Values needed for LetsMesh status and packet shaping (from node + radio + module)."""

    radio_config: str
    status_interval: int
    model: str
    app_version: str
    firmware_version: str
    disallowed_packet_type_codes: frozenset[int]


def build_letsmesh_publish_context(
    app: AppConfig,
    lm: LetsmeshModuleConfig,
    *,
    app_version: str,
) -> LetsmeshPublishContext:
    return LetsmeshPublishContext(
        radio_config=_radio_config_string(app.radio),
        status_interval=lm.status_interval,
        model=lm.model,
        app_version=app_version,
        firmware_version=resolve_letsmesh_firmware_version(
            app_version=app_version,
            override=lm.firmware_version,
        ),
        disallowed_packet_type_codes=lm.disallowed_packet_type_codes,
    )
