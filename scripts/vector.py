"""Scope receiver changes and collector enrollment to Talos creation."""

from talos import OperationError

from inventories.default.assignments.vector import collector_for
from scripts.global_registry import read_inventory


def finish_logging(host, components):
    from commands.provision import REQUIREMENTS, ROOT, declarations, guest_uuid, read_targets, run

    snapshot = read_inventory()
    server, = (member for member, _ in snapshot.members if member.name == host.name)
    collector = collector_for(server, snapshot.members)
    targets = read_targets([collector.name], "vector-aggregator", snapshot=snapshot)
    if targets[collector.name]["address"] != collector.address:
        raise OperationError("unexpected receiver address")
    identity = guest_uuid(collector.name, snapshot)
    values = {"recipe_host": collector.name, "recipe_machine_id": identity, "recipe_address": collector.address}
    limit = collector.name
    required = {}
    if "vector-agent" in components:
        playbook = "vector-receivers.yml"
    else:
        if collector.name != host.name or identity != host.machine_id:
            raise OperationError("unexpected collector allocation")
        monitor, = (peer for peer, recipe in snapshot.members if "zabbix-server" in recipe.components)
        limit += "," + monitor.name
        required = declarations(REQUIREMENTS / "zabbix-service-checks.yml")
        playbook = "zabbix-enroll-collector.yml"
    if run(ROOT / "playbooks/operations" / playbook, required, ["--limit", limit],
           transient=values, snapshot=snapshot):
        raise OperationError(f"{playbook} failed")
