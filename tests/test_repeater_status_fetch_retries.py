"""Retry behaviour when repeater GET_STATUS returns a non-stats payload."""

from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from pymc_observer.config import RepeaterConfig, RepeaterCredentials
from pymc_observer.repeater_status import (
    RepeaterStatusError,
    fetch_repeater_status_for_contact,
)


def _pk() -> str:
    return "ab" * 32


def _rep() -> RepeaterConfig:
    return RepeaterConfig(
        enabled=True,
        alias="r1",
        public_key=_pk(),
        path=[],
        credentials=RepeaterCredentials(guest_key_present=True, guest="x"),
    )


def test_fetch_repeater_status_retries_on_bad_payload_then_ok() -> None:
    log = logging.getLogger("test_repeater_status_fetch")
    node = MagicMock()
    node.send_logout = AsyncMock(return_value={"success": True})

    bad_proto = {
        "success": True,
        "response": "Unknown telemetry LPP data (9 bytes, ts:1)",
        "parsed_data": {
            "type": "telemetry",
            "formatted": "Unknown telemetry LPP data (9 bytes, ts:1)",
            "reflected_timestamp": 1,
            "sensor_count": 0,
            "sensors": [],
        },
    }
    good_stats = {
        "reflected_timestamp": 2,
        "batt_milli_volts": 3700,
        "curr_tx_queue_len": 0,
        "noise_floor": 0,
        "last_rssi": 0,
        "n_packets_recv": 0,
        "n_packets_sent": 0,
        "total_air_time_secs": 0,
        "total_up_time_secs": 0,
        "n_sent_flood": 0,
        "n_sent_direct": 0,
        "n_recv_flood": 0,
        "n_recv_direct": 0,
        "err_events": 0,
        "last_snr_x4": 0,
        "n_direct_dups": 0,
        "n_flood_dups": 0,
        "total_rx_air_time_secs": 0,
        "n_recv_errors": 0,
    }
    good_proto = {
        "success": True,
        "response": "ok",
        "parsed_data": good_stats,
    }

    proto_calls: list[object] = []

    async def fake_proto(*a: object, **k: object) -> dict:
        proto_calls.append(())
        if len(proto_calls) == 1:
            return bad_proto
        return good_proto

    sleeps: list[float] = []

    async def track_sleep(delay: float) -> None:
        sleeps.append(delay)

    async def main() -> dict:
        with (
            patch(
                "pymc_observer.repeater_status._send_login_with_path",
                new_callable=AsyncMock,
                return_value={"success": True, "reason": "ok"},
            ),
            patch(
                "pymc_observer.repeater_status._send_protocol_request_with_path",
                new_callable=AsyncMock,
                side_effect=fake_proto,
            ),
            patch(
                "pymc_observer.repeater_status.asyncio.sleep",
                new_callable=AsyncMock,
                side_effect=track_sleep,
            ),
        ):
            return await fetch_repeater_status_for_contact(node, _rep(), log=log)

    out = asyncio.run(main())

    assert len(proto_calls) == 2
    assert len(sleeps) == 1
    assert abs(sleeps[0] - 1.0) < 1e-6
    assert out["stats"] == good_stats
    node.send_logout.assert_awaited_once()


def test_fetch_repeater_status_raises_after_max_bad_payloads() -> None:
    log = logging.getLogger("test_repeater_status_fetch")
    node = MagicMock()
    node.send_logout = AsyncMock(return_value={"success": True})

    bad_proto = {
        "success": True,
        "response": "telemetry",
        "parsed_data": {"type": "telemetry"},
    }

    async def main() -> None:
        with (
            patch(
                "pymc_observer.repeater_status._send_login_with_path",
                new_callable=AsyncMock,
                return_value={"success": True, "reason": "ok"},
            ),
            patch(
                "pymc_observer.repeater_status._send_protocol_request_with_path",
                new_callable=AsyncMock,
                return_value=bad_proto,
            ),
            patch("pymc_observer.repeater_status.asyncio.sleep", new_callable=AsyncMock),
        ):
            with pytest.raises(RepeaterStatusError, match="unexpected status payload"):
                await fetch_repeater_status_for_contact(node, _rep(), log=log)

    asyncio.run(main())

    assert not node.send_logout.await_args_list
