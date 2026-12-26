"""Run host operations under the controller lock, resolving new families first."""

import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import talos

from inventories.default.recipes import RECIPES, family
from scripts.builds import Operation, reserve
from scripts.global_registry import Registry, client, one
from scripts.infrastructure import LOCK, build_host_operations


def summary(row):
    return {key: row[key] for key in ("name", "state", "step", "updated_at", "address", "scope", "vmid")}


def execute(api, action, name):
    if name in RECIPES:
        if action == "status":
            rows = list(api.rows("builds", family=name, include_deleted=1))
            print(json.dumps([summary(r) for i, r in enumerate(rows)
                              if i == 0 or r["state"] not in ("READY", "DELETED")], sort_keys=True))
            return
        if action != "create":
            raise talos.ConfigurationError("this action requires an individual hostname")
        row, lease = reserve(api, name)
    else:
        if not family(name):
            raise talos.ConfigurationError("unknown family or invalid hostname")
        row = one(r for r in api.rows("builds", family=family(name)) if r["name"] == name)
        if not row:
            if action == "create":
                raise talos.ConfigurationError("no build reservation for this name, use create FAMILY")
            talos.host_action(build_host_operations(action, name), action, name)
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
            print(f"{op.name}: inspect host-ctl status {op.name} before resuming host-ctl create {op.name}",
                  file=sys.stderr)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(prog="host-ctl", allow_abbrev=False)
    parser.add_argument("action", choices=("create", "status", "stage", "start", "stop", "in", "out", "delete"))
    parser.add_argument("target", metavar="FAMILY|HOST")
    args = parser.parse_args(argv)
    try:
        with talos.exclusive(LOCK, args.action != "status"):
            if args.action == "stage":
                talos.host_action(build_host_operations(args.action, args.target), args.action, args.target)
            else:
                with client() as session:
                    execute(Registry(session), args.action, args.target)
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
