"""CLI: ``mc-observer`` — config-driven repeater helpers (list/show/status)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pymc_observer.config import ConfigError, default_config_path, load_config_path
from pymc_observer.formatting import (
    format_repeater_detail,
    format_repeater_line,
    format_repeater_status_report,
)
from pymc_observer.repeater_status import RepeaterStatusError, run_repeater_status_sync


def _load_app(config: Path | None):
    path = config or default_config_path()
    if not path.is_file():
        print(f"Config not found: {path}", file=sys.stderr)
        sys.exit(1)
    return load_config_path(path), path


def _cmd_repeaters_list(app) -> None:
    if not app.repeaters:
        print("(no repeaters in config)")
        return
    for r in app.repeaters:
        print(format_repeater_line(r))


def _cmd_repeaters_show(app, selector: str) -> None:
    sel = selector.strip()
    if not sel:
        print("selector must be non-empty", file=sys.stderr)
        sys.exit(1)
    for r in app.repeaters:
        if r.alias == sel or r.public_key == sel:
            print(format_repeater_detail(r))
            return
    print(f"No repeater matching {sel!r}", file=sys.stderr)
    sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="mc-observer",
        description="Mesh observer CLI (repeater registry, status, future telemetry).",
    )
    parser.add_argument(
        "--config",
        "-c",
        type=Path,
        default=None,
        help="Path to JSON config (default: MC_OBSERVER_CONFIG or ./config.json)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    rep = sub.add_parser("repeaters", help="Commands for configured repeaters")
    rep_sub = rep.add_subparsers(dest="repeater_command", required=True)

    rep_sub.add_parser("list", help="Print all repeaters from config")

    p_show = rep_sub.add_parser("show", help="Print one repeater by alias or publicKey")
    p_show.add_argument("selector", help="alias or full publicKey string")

    p_status = rep_sub.add_parser(
        "status",
        help="Guest login + MeshCore GET_STATUS (decoded stats; requires radio hardware)",
    )
    p_status.add_argument("selector")

    p_telem = rep_sub.add_parser(
        "telemetry",
        help="Fetch repeater telemetry from the mesh (not implemented in this skeleton)",
    )
    p_telem.add_argument("selector")

    args = parser.parse_args()

    try:
        app, _path = _load_app(args.config)
    except ConfigError as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)

    if args.command != "repeaters":
        parser.error(f"unknown command {args.command!r}")

    if args.repeater_command == "list":
        _cmd_repeaters_list(app)
    elif args.repeater_command == "show":
        _cmd_repeaters_show(app, args.selector)
    elif args.repeater_command == "status":
        try:
            result = run_repeater_status_sync(app, args.selector, config_path=_path)
        except RepeaterStatusError as e:
            print(str(e), file=sys.stderr)
            sys.exit(3)
        except RuntimeError as e:
            print(str(e), file=sys.stderr)
            sys.exit(3)
        stats = result["stats"]
        print(
            format_repeater_status_report(
                stats,
                alias=str(result.get("alias", "")),
                public_key=str(result.get("public_key", "")),
            )
        )
        login = result.get("login") or {}
        proto = result.get("protocol") or {}
        print("")
        print(f"login rtt_ms: {login.get('rtt_ms')}  {login.get('reason', '')}")
        print(f"status rtt_ms: {proto.get('rtt_ms')}  {proto.get('reason', '')}")
    elif args.repeater_command == "telemetry":
        print("telemetry: not implemented yet (requires live MeshNode session)", file=sys.stderr)
        sys.exit(3)
    else:
        parser.error(f"unknown repeaters subcommand {args.repeater_command!r}")
