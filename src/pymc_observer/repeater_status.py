"""One-shot repeater status fetch: guest login then MeshCore GET_STATUS (0x01)."""

from __future__ import annotations

import asyncio
import logging
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from pymc_core.node.node import MeshNode
from pymc_core.protocol import PacketBuilder

from pymc_observer.config import AppConfig, RepeaterConfig, mesh_node_config_dict
from pymc_observer.formatting import format_repeater_status_oneline
from pymc_observer.identity_store import load_or_create_local_identity, resolve_identity_path
from pymc_observer.radio import build_sx1262_radio
from pymc_observer.repeater_stats import REQ_TYPE_GET_STATUS, decode_repeater_status_payload


class RepeaterStatusError(RuntimeError):
    """Raised when repeater status cannot be retrieved."""


@dataclass
class RepeaterContact:
    """Minimal contact object expected by pyMC_Core handlers."""

    name: str
    public_key: str
    out_path: list[str | int] = field(default_factory=list)
    last_login_success: int = 0
    is_admin: bool = False


class SimpleContactBook:
    """Contact storage: ``get_by_name``, ``contacts``, ``list_contacts``."""

    def __init__(self, contacts: list[RepeaterContact]) -> None:
        self.contacts = contacts

    def get_by_name(self, name: str) -> Optional[RepeaterContact]:
        for c in self.contacts:
            if c.name == name:
                return c
        return None

    def list_contacts(self) -> list[RepeaterContact]:
        return list(self.contacts)


def _normalize_hex_public_key(pk: str) -> str:
    s = pk.strip()
    if len(s) != 64:
        raise RepeaterStatusError(
            f"publicKey must be 64 hex characters (32 bytes), got length {len(s)}"
        )
    try:
        bytes.fromhex(s)
    except ValueError as e:
        raise RepeaterStatusError(f"publicKey is not valid hex: {e}") from e
    return s.upper()


def build_repeater_contact_book(app: AppConfig) -> SimpleContactBook:
    """Build a contact book from all **enabled** repeaters in ``app`` (for serve-time ``MeshNode``)."""
    contacts: list[RepeaterContact] = []
    for r in app.repeaters:
        if not r.enabled:
            continue
        pk = _normalize_hex_public_key(r.public_key)
        contacts.append(RepeaterContact(name=r.alias, public_key=pk, out_path=list(r.path)))
    return SimpleContactBook(contacts)


def resolve_repeater(app: AppConfig, selector: str) -> RepeaterConfig:
    sel = selector.strip()
    if not sel:
        raise RepeaterStatusError("selector must be non-empty")
    for r in app.repeaters:
        if r.alias == sel or r.public_key.upper() == sel.upper():
            return r
    raise RepeaterStatusError(f"No repeater matching {sel!r}")


def _apply_routed_direct_path(pkt: Any, out_path: list[str | int]) -> None:
    """Set DIRECT route with optional path hops (same rules as ``create_text_message``)."""
    routing_path = PacketBuilder._validate_routing_path(list(out_path or []))
    ptype = pkt.get_payload_type()
    if routing_path:
        pkt.path = bytearray(routing_path)
        pkt.path_len = len(pkt.path)
        pkt.header = PacketBuilder._create_header(ptype, "direct", has_routing_path=True)
    else:
        pkt.path_len = 0
        pkt.path = bytearray()
        pkt.header = PacketBuilder._create_header(ptype, "direct", has_routing_path=False)


def _install_meshcore_stats_parser(node: MeshNode) -> None:
    """Replace buggy 16-bit-only stats unpack in pyMC_Core with MeshCore struct layout."""

    handler = node.dispatcher.protocol_response_handler
    orig = handler._parse_stats_response

    def _patched(self: Any, data: bytes) -> Optional[dict[str, Any]]:
        # Firmware returns exactly 4 + sizeof(RepeaterStats) bytes (60). Telemetry is variable
        # with non-zero tail; do not mis-parse it as stats.
        if len(data) < 60:
            return orig(data)
        if len(data) > 60 and any(data[60:]):
            return orig(data)
        payload = data[:60]
        try:
            st = decode_repeater_status_payload(payload)
        except ValueError:
            return orig(data)
        if st["batt_milli_volts"] > 25_000:
            return orig(data)
        line = format_repeater_status_oneline(st)
        return {"raw": st, "formatted": line, "type": "stats"}

    handler._parse_stats_response = types.MethodType(_patched, handler)


_STATS_PARSER_ATTR = "_pymc_observer_meshcore_stats_parser"

# Transient radio/stack races can surface unrelated protocol payloads (e.g. telemetry)
# as the "status" response; brief pause then full retry usually succeeds.
_REPEATER_STATUS_FETCH_MAX_ATTEMPTS = 3
_REPEATER_STATUS_FETCH_RETRY_SLEEP_SEC = 5.0


def ensure_meshcore_stats_parser(node: MeshNode) -> None:
    """Install :func:`_install_meshcore_stats_parser` at most once per ``node`` instance."""
    if getattr(node, _STATS_PARSER_ATTR, False):
        return
    _install_meshcore_stats_parser(node)
    setattr(node, _STATS_PARSER_ATTR, True)


async def fetch_repeater_status_for_contact(
    node: MeshNode,
    rep: RepeaterConfig,
    *,
    log: logging.Logger,
) -> dict[str, Any]:
    """Guest login + GET_STATUS using an already-started :class:`MeshNode` that lists this repeater."""
    if not rep.enabled:
        raise RepeaterStatusError(f"repeater {rep.alias!r} is disabled in config")
    login_pw = rep.credentials.login_password()
    pk = _normalize_hex_public_key(rep.public_key)
    out_path: list[str | int] = list(rep.path)

    last_err: str | None = None
    login: dict[str, Any] = {}
    proto: dict[str, Any] = {}

    for attempt in range(1, _REPEATER_STATUS_FETCH_MAX_ATTEMPTS + 1):
        login = await _send_login_with_path(node, rep.alias, login_pw, out_path)
        if not login.get("success"):
            last_err = str(login.get("reason", "login failed"))
            if attempt < _REPEATER_STATUS_FETCH_MAX_ATTEMPTS:
                log.warning(
                    "repeater %s status fetch login failed (attempt %s/%s): %s; retrying in %ss",
                    rep.alias,
                    attempt,
                    _REPEATER_STATUS_FETCH_MAX_ATTEMPTS,
                    last_err,
                    _REPEATER_STATUS_FETCH_RETRY_SLEEP_SEC,
                )
                await asyncio.sleep(_REPEATER_STATUS_FETCH_RETRY_SLEEP_SEC)
            continue

        proto = await _send_protocol_request_with_path(
            node,
            rep.alias,
            REQ_TYPE_GET_STATUS,
            b"",
            out_path,
            wait_timeout=15.0,
        )
        if not proto.get("success"):
            last_err = str(proto.get("reason", "status request failed"))
            if attempt < _REPEATER_STATUS_FETCH_MAX_ATTEMPTS:
                log.warning(
                    "repeater %s GET_STATUS failed (attempt %s/%s): %s; retrying in %ss",
                    rep.alias,
                    attempt,
                    _REPEATER_STATUS_FETCH_MAX_ATTEMPTS,
                    last_err,
                    _REPEATER_STATUS_FETCH_RETRY_SLEEP_SEC,
                )
                await asyncio.sleep(_REPEATER_STATUS_FETCH_RETRY_SLEEP_SEC)
            continue

        stats = proto.get("parsed_data")
        if not isinstance(stats, dict) or "batt_milli_volts" not in stats:
            last_err = (
                f"unexpected status payload: {proto.get('response')!r} / "
                f"{proto.get('parsed_data')!r}"
            )
            if attempt < _REPEATER_STATUS_FETCH_MAX_ATTEMPTS:
                log.warning(
                    "repeater %s unexpected status payload (attempt %s/%s); retrying in %ss",
                    rep.alias,
                    attempt,
                    _REPEATER_STATUS_FETCH_MAX_ATTEMPTS,
                    _REPEATER_STATUS_FETCH_RETRY_SLEEP_SEC,
                )
                await asyncio.sleep(_REPEATER_STATUS_FETCH_RETRY_SLEEP_SEC)
            continue

        try:
            logout = await node.send_logout(rep.alias)
        except Exception as e:
            log.debug("logout after status failed (ignored): %s", e)
            logout = {"success": False, "reason": str(e)}
        return {
            "alias": rep.alias,
            "public_key": pk,
            "login": login,
            "protocol": proto,
            "stats": stats,
            "logout": logout,
        }

    raise RepeaterStatusError(last_err or "repeater status failed after retries")


async def _send_login_with_path(
    node: MeshNode,
    repeater_name: str,
    password: str,
    out_path: list[str | int],
) -> dict[str, Any]:
    """Same contract as ``MeshNode.send_login`` but applies ``out_path`` to the login packet."""
    contact = node._get_contact_or_raise(repeater_name)

    with node._time_operation() as get_rtt:
        contact_pubkey = bytes.fromhex(contact.public_key)
        dest_hash = contact_pubkey[0] if len(contact_pubkey) > 0 else 0

        node._find_and_call_handler_method("store_login_password", dest_hash, password)

        pkt = PacketBuilder.create_login_packet(
            contact=contact, local_identity=node.identity, password=password
        )
        _apply_routed_direct_path(pkt, out_path)

        login_result: dict[str, Any] = {"success": False, "data": {}}
        login_event = asyncio.Event()

        def login_response_callback(success: bool, response_data: dict) -> None:
            login_result["success"] = success
            login_result["data"] = response_data
            login_event.set()

        node._find_and_call_handler_method("set_login_callback", login_response_callback)

        try:
            await node.dispatcher.send_packet(pkt, wait_for_ack=False)

            try:
                await asyncio.wait_for(login_event.wait(), timeout=15.0)
            except asyncio.TimeoutError:
                node.logger.warning("Login timeout for repeater '%s'", repeater_name)
                return {
                    "success": False,
                    "repeater": repeater_name,
                    "command": "login",
                    "rtt_ms": round(get_rtt(), 2),
                    "reason": "Login response timeout",
                }

            rtt = get_rtt()
            success = bool(login_result["success"])
            response_data = login_result["data"]

            if success:
                reason = (
                    "Login successful - Admin: "
                    f"{'Yes' if response_data.get('is_admin') else 'No'}"
                )
            else:
                error_msg = response_data.get("error", "Login failed")
                reason = f"Login failed: {error_msg}"

            return {
                "success": success,
                "repeater": repeater_name,
                "command": "login",
                "rtt_ms": round(rtt, 2),
                "is_admin": bool(response_data.get("is_admin", False)),
                "keep_alive_interval": response_data.get("keep_alive_interval", 0),
                "reason": reason,
            }
        finally:
            node._find_and_call_handler_method("set_login_callback", None)


async def _send_protocol_request_with_path(
    node: MeshNode,
    repeater_name: str,
    protocol_code: int,
    data: bytes,
    out_path: list[str | int],
    *,
    wait_timeout: float = 15.0,
) -> dict[str, Any]:
    """Like ``MeshNode.send_protocol_request`` but applies ``out_path`` to the REQ packet."""
    contact = node._get_contact_or_raise(repeater_name)

    with node._time_operation() as get_rtt:
        contact_hash = bytes.fromhex(contact.public_key)[0]
        waiter = node._ResponseWaiter()

        if not hasattr(node.dispatcher, "protocol_response_handler"):
            raise RepeaterStatusError("Protocol response handler not available")

        node.dispatcher.protocol_response_handler.set_response_callback(
            contact_hash, waiter.callback
        )

        try:
            pkt, _ = PacketBuilder.create_protocol_request(
                contact=contact,
                local_identity=node.identity,
                protocol_code=protocol_code,
                data=data,
            )
            _apply_routed_direct_path(pkt, out_path)

            await node.dispatcher.send_packet(pkt, wait_for_ack=False)
            result = await waiter.wait(wait_timeout)
            rtt = get_rtt()

            if result.get("timeout"):
                return {
                    "success": False,
                    "repeater": repeater_name,
                    "command": f"protocol_0x{protocol_code:02X}",
                    "protocol_code": protocol_code,
                    "response": None,
                    "parsed_data": {},
                    "rtt_ms": round(rtt, 2),
                    "ack_received": False,
                    "reason": f"Protocol 0x{protocol_code:02X} timeout",
                }

            return {
                "success": bool(result["success"]),
                "repeater": repeater_name,
                "command": f"protocol_0x{protocol_code:02X}",
                "protocol_code": protocol_code,
                "response": result["text"],
                "parsed_data": result["parsed"],
                "rtt_ms": round(rtt, 2),
                "ack_received": False,
                "reason": (
                    f"Protocol 0x{protocol_code:02X} "
                    f"{'successful' if result['success'] else 'failed'}"
                ),
            }
        finally:
            node.dispatcher.protocol_response_handler.clear_response_callback(contact_hash)


async def fetch_repeater_status(
    app: AppConfig,
    selector: str,
    *,
    log: Optional[logging.Logger] = None,
    config_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Return login + protocol result dicts and decoded ``stats`` (if successful)."""
    if config_path is not None and not config_path.is_file():
        raise RepeaterStatusError(f"config not found: {config_path}")
    log = log or logging.getLogger("pymc_observer.repeater_status")
    rep = resolve_repeater(app, selector)
    if not rep.enabled:
        raise RepeaterStatusError(f"repeater {rep.alias!r} is disabled in config")

    pk = _normalize_hex_public_key(rep.public_key)
    out_path: list[str | int] = list(rep.path)

    radio = build_sx1262_radio(app.radio)
    identity = load_or_create_local_identity(resolve_identity_path(app))
    mesh_cfg = mesh_node_config_dict(app)
    contact = RepeaterContact(name=rep.alias, public_key=pk, out_path=out_path)
    book = SimpleContactBook([contact])
    node = MeshNode(
        radio=radio,
        local_identity=identity,
        config=mesh_cfg,
        contacts=book,
        logger=log,
    )
    ensure_meshcore_stats_parser(node)

    start_task = asyncio.create_task(node.start())
    await asyncio.sleep(0.15)

    try:
        return await fetch_repeater_status_for_contact(node, rep, log=log)
    finally:
        start_task.cancel()
        try:
            await start_task
        except asyncio.CancelledError:
            pass


def run_repeater_status_sync(
    app: AppConfig,
    selector: str,
    *,
    config_path: Optional[Path] = None,
) -> dict[str, Any]:
    """Run :func:`fetch_repeater_status` in a fresh event loop (CLI entry)."""
    return asyncio.run(fetch_repeater_status(app, selector, config_path=config_path))
