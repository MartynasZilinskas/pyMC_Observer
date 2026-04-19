"""CLI entrypoint (no hardware)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from pymc_observer import cli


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
