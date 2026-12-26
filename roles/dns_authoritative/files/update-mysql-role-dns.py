#!/usr/bin/python3 -I
"""Adapt the controller's ReplicaSet role records to the local NSD include."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, "/usr/local/lib/alflag")
from themis.dns.nsd import ZoneFile, render_cnames  # noqa: E402


def role_records(aliases, ttl):
    if not 30 <= ttl <= 60:
        raise ValueError("expected a MySQL role TTL of 30 to 60 seconds")
    if set(aliases) != {"mysql-shared-primary", "mysql-shared-replica"} or not aliases["mysql-shared-primary"]:
        raise ValueError("expected a primary and an optional replica")
    return "; Managed from MySQL InnoDB ReplicaSet runtime status.\n" + render_cnames(aliases, ttl)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--zone-name", required=True)
    parser.add_argument("--zone-file", required=True, type=Path)
    parser.add_argument("--record-file", required=True, type=Path)
    parser.add_argument("--applied-state-file", required=True, type=Path)
    parser.add_argument("--aliases", type=json.loads)
    parser.add_argument("--ttl", type=int)
    parser.add_argument("--expected-serial", type=int)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--validate", action="store_true")
    operation.add_argument("--inspect", action="store_true")
    operation.add_argument("--target-serial", type=int)
    args = parser.parse_args()
    zone = ZoneFile(args.zone_name, args.zone_file, args.record_file, args.applied_state_file)
    if args.validate:
        zone.validate()
        return
    if args.aliases is None or args.ttl is None:
        parser.error("expected --aliases and --ttl")
    desired = role_records(args.aliases, args.ttl)
    if args.inspect:
        state = zone.inspect(desired)
    elif args.expected_serial is not None:
        state = zone.update(desired, expected_serial=args.expected_serial, target_serial=args.target_serial)
    else:
        parser.error("expected --expected-serial with --target-serial")
    print(json.dumps(state))


if __name__ == "__main__":
    main()
