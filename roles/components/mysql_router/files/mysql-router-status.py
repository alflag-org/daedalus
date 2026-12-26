"""Daedalus bindings for client-local Router checks."""

import argparse
import sys
from pathlib import Path


def main():
    sys.path.insert(0, "/usr/local/lib/alflag")
    from themis.mysql.router import Router

    parser = argparse.ArgumentParser(allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("monitor")
    verify = commands.add_parser("verify")
    verify.add_argument("--state-file", required=True, type=Path)
    verify.add_argument("--primary", required=True)
    verify.add_argument("--secondary")
    verify.add_argument("--allow-fallback", action="store_true")
    args = parser.parse_args()

    # The agent can invoke only "monitor". Neither credentials nor SQL are
    # accepted as input, and only the health bit crosses the privilege boundary.
    router = Router(
        defaults_file=Path("/etc/mysqlrouter/monitor.cnf"),
        user="mysql_router_monitor",
        rw_port=6446,
        ro_port=6447,
        split_port=6450,
        state_file=getattr(args, "state_file", None),
    )
    if args.command == "monitor":
        try:
            print(int(router.status().healthy))
        except (OSError, ValueError, RuntimeError):
            # Agent output is a numeric metric, including unexpected local errors.
            print(0)
        return
    try:
        router.status().verify(
            args.primary,
            args.secondary or None,
            require_secondary=not args.allow_fallback,
        )
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None


if __name__ == "__main__":
    main()
