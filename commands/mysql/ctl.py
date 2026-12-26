"""Check the shared ReplicaSet or explicitly change its primary."""

import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from atlas_core.secrets import SecretConfigurationError, SecretResolutionError
from talos import AuthenticationError, OperationError, exclusive

from commands import provision
from inventories.default.assignments.mysql import topology_operation
from scripts.global_registry import read_inventory
from scripts.infrastructure import LOCK
from scripts.operation_log import record


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mysql-ctl", description=__doc__, allow_abbrev=False)
    operations = parser.add_subparsers(dest="action", required=True)
    status = operations.add_parser("status", help="check both members or verify a specific writer", allow_abbrev=False)
    status.add_argument("target", nargs="?", metavar="PRIMARY", help="verify this writer even in degraded service")
    for action, description in (
        ("switchover", "move writes on a healthy pair"),
        ("failover", "promote a survivor after external fencing, accepting possible data loss"),
    ):
        operation = operations.add_parser(action, help=description, description=description, allow_abbrev=False)
        operation.add_argument("target", metavar="TARGET")
        operation.add_argument("--dry-run", action="store_true", help="inspect prerequisites and run AdminAPI dry run")
        if action == "failover":
            operation.add_argument("--fenced", required=True, metavar="OLD_PRIMARY",
                                   help="attest that this host has already been isolated")
            operation.add_argument("--confirm", required=True, metavar="force:TARGET",
                                   help="acknowledge possible transaction loss")
    parser.set_defaults(dry_run=False, fenced=None, confirm=None)
    args = parser.parse_args(argv)
    try:
        with exclusive(LOCK):
            snapshot = read_inventory()
            hosts, inputs = topology_operation(snapshot.members, args.action, args.target,
                                               fenced=args.fenced, confirmation=args.confirm)
            for host in hosts:
                provision.check_host(host)
            playbook = provision.ROOT / "playbooks/operations" / f"mysql-{args.action}.yml"
            required = provision.declarations(provision.REQUIREMENTS / "mysql-topology.yml")
            arguments = ["--limit", ",".join(hosts)]
            if args.dry_run or args.action == "status":
                arguments.append("--check")
            action = f"{args.action}-dry-run" if args.dry_run else args.action
            record("mysql-ctl", action, args.target or hosts[0])
            result = provision.run(playbook, required, arguments, transient=inputs, snapshot=snapshot)
            if not result and args.action == "status":
                print(f"Verified writable primary {args.target}" if args.target else "Verified healthy ReplicaSet")
            if result and args.action != "status" and not args.dry_run:
                print("Inspect the current writer before retrying. Promotion may have completed.", file=sys.stderr)
            return result
    except (SecretConfigurationError, SecretResolutionError):
        print("mysql-ctl: check the Atlas secret provider and topology secret mapping", file=sys.stderr)
    except (ValueError, AuthenticationError, OperationError, OSError, subprocess.SubprocessError):
        print("mysql-ctl: check inventory membership, target, authorization and controller access", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
