"""Run host operations under the controller lock, resolving new families first."""

import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import talos

from inventories.default.naming import HOSTNAME
from inventories.default.recipes import RECIPES, legacy_family
from scripts.builds import Operation, reserve
from scripts.global_registry import Registry, client, one
from scripts.infrastructure import LOCK, build_host_operations


def summary(row):
    return {key: row[key] for key in (
        "name", "family", "location", "serial", "serial_scope", "state", "step", "updated_at", "address", "scope", "vmid",
    )}


def execute(api, action, name, *, selector=None):
    if not HOSTNAME.fullmatch(name):
        raise talos.ConfigurationError("invalid hostname or family")
    if selector == "family" or (selector is None and name in RECIPES):
        if name not in RECIPES:
            raise talos.ConfigurationError("unknown family")
        if action == "status":
            rows = list(api.rows("builds", family=name, include_deleted=1))
            print(json.dumps([summary(r) for i, r in enumerate(rows)
                              if i == 0 or r["state"] not in ("READY", "DELETED")], sort_keys=True))
            return
        if action != "create":
            raise talos.ConfigurationError("this action requires an individual hostname, use --host NAME")
        row, lease = reserve(api, name)
    else:
        row = one(api.rows("builds", name=name, include_deleted=1))
        if not row:
            if action == "create" or legacy_family(name) not in RECIPES:
                raise talos.ConfigurationError("no registered guest with this name, use create FAMILY for new builds")
            talos.host_action(build_host_operations(action, name), action, name)
            return
        if row["name"] != name or row["family"] not in RECIPES:
            raise talos.ConfigurationError("unexpected build identity")
        if row["state"] == "DELETED":
            if action != "status":
                raise talos.OperationError("this guest has been retired")
            print(json.dumps(summary(row), sort_keys=True))
            return
        lease = str(uuid4())
    op = Operation(api, row, lease, action)
    if action == "status":
        result = summary(row)
        if row["identity"]:
            with redirect_stdout(sys.stderr):
                result.update(op.run())
        print(json.dumps(result, sort_keys=True))
        if result.get("health") == "UNCONFIRMED":
            raise talos.OperationError("fresh readiness check failed")
        return
    try:
        op.run()
    except Exception:
        if action == "create":
            print(f"{op.name}: inspect host-ctl status --host {op.name} before resuming host-ctl create --host {op.name}",
                  file=sys.stderr)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(prog="host-ctl", allow_abbrev=False)
    parser.add_argument("action", choices=("create", "status", "stage", "start", "stop", "in", "out", "delete"))
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("target", nargs="?", metavar="FAMILY|HOST")
    target.add_argument("--host", help="select one exact hostname, even when it matches a family")
    target.add_argument("--family", help="select a recipe for creation or allocation history")
    args = parser.parse_args(argv)
    if args.family is not None and args.action not in ("create", "status"):
        parser.error("--family only applies to create and status")
    selector = "family" if args.family is not None else "host" if args.host is not None else None
    name = args.target if selector is None else getattr(args, selector)
    try:
        with talos.exclusive(LOCK, args.action != "status"):
            if args.action == "stage":
                talos.host_action(build_host_operations(args.action, name), args.action, name)
            else:
                with client() as session:
                    execute(Registry(session), args.action, name, selector=selector)
        return 0
    except (talos.AuthenticationError, talos.ConfigurationError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    except talos.OperationError as error:
        print(f"Error: {error}", file=sys.stderr)
    except Exception:
        print("Error: host operation failed, inspect inventory and provider state", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
