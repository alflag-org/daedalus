"""Check build prerequisites and bind acceptance evidence to one registered guest."""

from secrets import token_hex

from talos import AuthenticationError, ConfigurationError, OperationError

from scripts.vector import apply, monitor, receiver


def check_services(recipe, members, *, location, target=None):
    """Reject unsupported services and unsafe additional instances before allocation."""
    services = recipe.service_components
    peers = [(server, item) for server, item in members if server.name != target]
    local = [item for server, item in peers if server.provider.location == location]
    collectors = [item for item in local if "vector-aggregator" in item.components]
    if not {"atlas-host", "ssh-server", "os-base"} <= set(recipe.components):
        raise ConfigurationError("build requires OS, SSH and Atlas acceptance")
    if services == {"vector-aggregator", "collector-monitoring"}:
        if collectors:
            raise ConfigurationError("this location already has a collector")
        return
    if not {"vector-agent", "build-agent"} <= services:
        raise ConfigurationError("build requires Vector and fresh Zabbix enrollment")
    if len(collectors) != 1:
        raise ConfigurationError("build requires one local Vector collector")
    if set(recipe.extra_groups) - {"cloudflare_ssh_targets"}:
        raise ConfigurationError("no automatic membership policy for this service")
    workload = services - {"vector-agent", "build-agent"}
    if workload == {"yomiage", "applications"}:
        if any("yomiage" in item.components for _, item in peers):
            raise ConfigurationError("another host already owns the yomiage Discord bot")
    elif workload == {"dokuwiki"}:
        if any("dokuwiki" in item.components for _, item in peers):
            raise ConfigurationError("another host already owns the wiki")
    elif workload == {"dns-recursive"}:
        if not any("dns-authoritative" in item.components for _, item in peers):
            raise ConfigurationError("no DNS authoritative peer for the resolver")
    elif workload and workload != {"dns-authoritative"}:
        raise ConfigurationError("no safe enrollment and readiness check for this service")


def preflight(recipe, snapshot, *, location, target=None):
    from commands.provision import REQUIREMENTS, declarations, resolve
    from inventories.default.components import COMPONENTS

    check_services(recipe, snapshot.members, location=location, target=target)
    monitor(snapshot)
    if sum(bool(getattr(peer, "controller", False)) for peer, _ in snapshot.members) != 1:
        raise ConfigurationError("expected one Vector certificate issuer")
    files = {COMPONENTS[component].secrets for component in recipe.components}
    files.add("zabbix-service-checks")
    try:
        resolve([name for source in files for name in declarations(REQUIREMENTS / f"{source}.yml").values()])
    except Exception:
        raise AuthenticationError("required service credentials unavailable") from None


def monitor_identity(name, target, snapshot):
    from commands.provision import guest_uuid

    if target["platform"] == "lxc":
        return {"recipe_monitor_mac": target["mac"]}
    return {"recipe_monitor_uuid": guest_uuid(name, snapshot)}


def verify(host, recipe, *, readonly=False):
    """Run after the direct application probes, before marking this build ready."""
    from commands.provision import read_targets
    from scripts.global_registry import read_inventory, slot_for

    snapshot = read_inventory()
    server, = (peer for peer, _ in snapshot.members if peer.name == host.name)
    check_services(recipe, snapshot.members, location=server.provider.location, target=host.name)
    monitor_name = monitor(snapshot)
    targets = read_targets([host.name, monitor_name], snapshot=snapshot)
    selected = targets[host.name]
    if (selected["address"] != host.address or slot_for(server) != host.external_id
            or tuple(selected["components"]) != recipe.components
            or (selected["platform"] == "lxc" and (not host.mac or selected["mac"] != host.mac))
            or (selected["platform"] == "vm" and not host.machine_id)):
        raise OperationError("build target identity changed before verification")
    collector = receiver(snapshot, server)
    values = {
        "recipe_host": host.name,
        "recipe_address": host.address,
        "recipe_slot": host.external_id,
        "recipe_collector": collector["recipe_host"],
        **({"recipe_collector_mac": collector["recipe_lxc_mac"]} if "recipe_lxc_mac" in collector
           else {"recipe_collector_uuid": collector["recipe_machine_id"]}),
        **monitor_identity(monitor_name, targets[monitor_name], snapshot),
        "recipe_probe": "heartbeat" if readonly else token_hex(16),
    }
    if selected["platform"] == "lxc":
        values["recipe_lxc_mac"] = host.mac
    else:
        values["recipe_machine_id"] = host.machine_id
    others = sorted({monitor_name, collector["recipe_host"]} - {host.name})
    enroll = not readonly and "build-agent" in recipe.components
    apply(snapshot, "build-acceptance.yml", values, include=",".join(others),
          secrets="zabbix-service-checks.yml" if enroll else "none.yml")


def retire_agent(recipe, guest):
    """Keep measurement history and release the address only after verified retirement."""
    from commands.provision import read_targets
    from scripts.global_registry import read_inventory, slot_for

    snapshot = read_inventory()
    if "build-agent" not in recipe.components or any(
            peer.name == guest.name or peer.address == guest.address for peer, _ in snapshot.members):
        raise OperationError("refusing to retire an active or unowned monitoring registration")
    name = monitor(snapshot)
    targets = read_targets([name], snapshot=snapshot)
    apply(snapshot, "zabbix-retire-build.yml", {
        "recipe_host": name,
        **monitor_identity(name, targets[name], snapshot),
        "recipe_slot": slot_for(guest),
        "retired_host": guest.name,
        "retired_address": guest.address,
    }, secrets="zabbix-service-checks.yml")
