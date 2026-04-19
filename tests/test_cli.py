"""CLI entrypoint (no hardware)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from pymc_observer import cli
from pymc_observer.repeater_stats import decode_repeater_status_payload

_PK64 = "01" * 32


def test_repeaters_list(capsys, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = tmp_path / "c.json"
    cfg.write_text(
        json.dumps(
            {
                "node": {"name": "n"},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {},
                "repeaters": [
                    {
                        "enabled": True,
                        "alias": "r1",
                        "publicKey": "pk1",
                        "path": [],
                        "credentials": {},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["mc-observer", "-c", str(cfg), "repeaters", "list"])
    cli.main()
    out = capsys.readouterr().out
    assert "r1" in out
    assert "pk1" in out


def test_repeaters_show(capsys, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    cfg = tmp_path / "c.json"
    cfg.write_text(
        json.dumps(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {},
                "repeaters": [
                    {
                        "enabled": True,
                        "alias": "r1",
                        "publicKey": "pk1",
                        "path": ["ab", "cd"],
                        "credentials": {"guest": "g"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["mc-observer", "-c", str(cfg), "repeaters", "show", "r1"])
    cli.main()
    out = capsys.readouterr().out
    assert "alias:" in out
    assert "AB -> CD" in out
    assert "login:" in out
    assert "[from: guest]" in out


def test_repeaters_status_empty_password_ok_with_mock(
    capsys, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Empty wire password is valid; CLI must not reject it before radio."""
    import struct

    blob = struct.pack(
        "<HHhhIIIIIIIIHhHHII",
        3700,
        2,
        -118,
        -45,
        100,
        50,
        10,
        3600,
        5,
        4,
        30,
        20,
        0,
        8,
        1,
        2,
        3,
        0,
    )
    stats = decode_repeater_status_payload(struct.pack("<I", 1) + blob)

    def fake_run(app, selector: str, *, config_path=None):
        return {
            "alias": "r1",
            "public_key": _PK64,
            "stats": stats,
            "login": {"rtt_ms": 1.0, "reason": "ok"},
            "protocol": {"rtt_ms": 2.0, "reason": "ok"},
        }

    cfg = tmp_path / "c.json"
    cfg.write_text(
        json.dumps(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {},
                "repeaters": [
                    {
                        "enabled": True,
                        "alias": "r1",
                        "publicKey": _PK64,
                        "path": [],
                        "credentials": {"password": ""},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli, "run_repeater_status_sync", fake_run)
    monkeypatch.setattr(
        sys,
        "argv",
        ["mc-observer", "-c", str(cfg), "repeaters", "status", "r1"],
    )
    cli.main()
    assert "batt_milli_volts" in capsys.readouterr().out


def test_repeaters_status_mocked_success(
    capsys, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import struct

    blob = struct.pack(
        "<HHhhIIIIIIIIHhHHII",
        3700,
        2,
        -118,
        -45,
        100,
        50,
        10,
        3600,
        5,
        4,
        30,
        20,
        0,
        8,
        1,
        2,
        3,
        0,
    )
    stats = decode_repeater_status_payload(struct.pack("<I", 99) + blob)

    def fake_run(app, selector: str, *, config_path=None):
        return {
            "alias": "r1",
            "public_key": _PK64,
            "stats": stats,
            "login": {"rtt_ms": 12.3, "reason": "Login successful - Admin: No"},
            "protocol": {"rtt_ms": 45.6, "reason": "Protocol 0x01 successful"},
        }

    cfg = tmp_path / "c.json"
    cfg.write_text(
        json.dumps(
            {
                "node": {},
                "radio": {"driver": "sx1262", "profile": "waveshare"},
                "service": {},
                "repeaters": [
                    {
                        "enabled": True,
                        "alias": "r1",
                        "publicKey": _PK64,
                        "path": [],
                        "credentials": {"guest": "secret"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cli, "run_repeater_status_sync", fake_run)
    monkeypatch.setattr(
        sys,
        "argv",
        ["mc-observer", "-c", str(cfg), "repeaters", "status", "r1"],
    )
    cli.main()
    out = capsys.readouterr().out
    assert "repeater:  r1" in out
    assert "batt_milli_volts" in out
    assert "login rtt_ms: 12.3" in out
    assert "status rtt_ms: 45.6" in out
