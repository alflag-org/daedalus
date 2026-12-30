"""Synchronize the verified receiver and its per-sender checks under the lifecycle lock."""

from talos import OperationError


def receiver(snapshot, server):
    from commands.provision import guest_uuid, read_targets
    from inventories.default.assignments.vector import collector_for

    collector = collector_for(server, snapshot.members)
    targets = read_targets([collector.name], "vector-aggregator", snapshot=snapshot)
    if targets[collector.name]["address"] != collector.address:
        raise OperationError("unexpected receiver address")
    return {
        "recipe_host": collector.name,
        **({"recipe_lxc_mac": targets[collector.name]["mac"]} if collector.platform == "lxc"
           else {"recipe_machine_id": guest_uuid(collector.name, snapshot)}),
        "recipe_address": collector.address,
    }


def apply(snapshot, playbook, values, *, secrets="none.yml", include=None):
    from commands.provision import REQUIREMENTS, ROOT, declarations, run

    limit = values["recipe_host"]
    if include:
        limit += "," + include
    required = declarations(REQUIREMENTS / secrets)
    if run(ROOT / "playbooks/operations" / playbook, required, ["--limit", limit],
           transient=values, snapshot=snapshot):
        raise OperationError(f"{playbook} failed")


def monitor(snapshot, *, retiring_server=False):
    names = [peer.name for peer, recipe in snapshot.members if "zabbix-server" in recipe.components]
    if not names and retiring_server:
        return None
    if len(names) != 1:
        raise OperationError("expected one monitoring server for Vector checks")
    return names[0]


def enroll_collector(host):
    from scripts.global_registry import read_inventory

    snapshot = read_inventory()
    server, = (member for member, _ in snapshot.members if member.name == host.name)
    values = receiver(snapshot, server)
    if (values["recipe_host"], values["recipe_address"], values.get("recipe_machine_id"),
            values.get("recipe_lxc_mac")) != (host.name, host.address, host.machine_id, host.mac):
        raise OperationError("unexpected collector allocation")
    apply(snapshot, "zabbix-enroll-collector.yml", values, secrets="zabbix-service-checks.yml",
          include=monitor(snapshot))


def sync_sender(snapshot, server, *, retiring=False, retiring_server=False):
    monitoring = monitor(snapshot, retiring_server=retiring_server)
    values = receiver(snapshot, server)
    apply(snapshot, "vector-receivers.yml", values)
    if monitoring:
        values["vector_retire_sender" if retiring else "vector_sync_sender"] = server.name
        apply(snapshot, "zabbix-vector.yml", values, secrets="zabbix-service-checks.yml")


def register_sender(host):
    from commands.provision import read_targets
    from scripts.global_registry import read_inventory

    snapshot = read_inventory()
    target = read_targets([host.name], "vector-agent", snapshot=snapshot)[host.name]
    if (target["address"], target.get("external_id"), target.get("mac")) != (
            host.address, host.external_id, host.mac):
        raise OperationError("unexpected sender allocation")
    server, = (member for member, _ in snapshot.members if member.name == host.name)
    sync_sender(snapshot, server)


def retire_sender(recipe, guest):
    from scripts.global_registry import read_inventory

    snapshot = read_inventory()
    if any(peer.name == guest.name or peer.address == guest.address for peer, _ in snapshot.members):
        raise OperationError("cannot retire a registered sender")
    sync_sender(snapshot, guest, retiring=True, retiring_server="zabbix-server" in recipe.components)
