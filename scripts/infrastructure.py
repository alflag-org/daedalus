"""Join reviewed site allocations to the Talos lifecycle library."""

from dataclasses import replace
from functools import partial
from pathlib import Path

from atlas_core import get_paths
from atlas_core.secrets import load_provider
from talos import VM, ConfigurationError, Host, Infrastructure, Machine, public_key

from inventories.default.machines import ATLAS, FedoraLXC, Guest, Physical, Ubuntu, addresses
from inventories.default.network import network
from inventories.default.placements import PLANNED, STAGING
from inventories.default.providers import Cluster
from scripts.global_registry import allocation_policy, container_policy, read_inventory
from scripts.operation_log import record

LOCK = get_paths().var / "daedalus.lock"
OPERATOR_KEY = Path.home() / ".ssh/infra.pub"


def build_images():
    # Include consumers that are still invisible to normal configuration runs.
    snapshot = read_inventory()
    plans = [p for p in PLANNED if p.kind == "lxc"]
    missing = [p for p in plans if p not in snapshot.placements]
    return build(replace(snapshot, placements=snapshot.placements + missing), plans=plans)


def build(snapshot=None, *, plans=()):
    if snapshot is None:
        snapshot = read_inventory()
    staging = [replace(item, provider=snapshot.providers["proxmox", item.provider.cluster]) for item in STAGING]
    return infrastructure(snapshot.providers.values(), snapshot.members, OPERATOR_KEY,
                          devices=snapshot.devices, staging=staging, plans=plans)


def build_host_operations(action, host):
    # Validate all reservations before excluding the controller from power operations.
    snapshot = read_inventory(action=action, target=host)
    plans = [p for p in PLANNED if action == "create" and p.kind == "lxc" and p.name == host]
    site = host_operations(build(snapshot, plans=plans), snapshot.members)
    if any(server.name == host for server, _ in snapshot.members):
        record("host-ctl", action, host)
    return site


def host_operations(site, selected):
    controllers = {server.name for server, _ in selected if isinstance(server, Guest) and server.controller}
    providers = [
        replace(provider, hosts=tuple(host for host in provider.hosts if host.machine.name not in controllers))
        for provider in site.providers.values()
    ]
    return Infrastructure(providers, atlas=site.atlas, secrets=site.secrets)


def infrastructure(providers, members, key, *, devices, staging=(), plans=()):
    try:
        clusters = [provider for provider in providers if isinstance(provider, Cluster)]
        if any(p.hosts for p in providers) or any(p.containers for p in clusters):
            raise ConfigurationError("assign hosts through the shared inventory")
        servers = [server for server, _ in members]
        if any(server.provider not in providers for server in servers):
            raise ConfigurationError("machine has no declared provider")
        ips = addresses(servers, devices)
        # Existing containers and Ubuntu guests never enter Talos' list of power targets.
        occupied = {(s.provider.cluster, s.vmid) for s in servers if isinstance(s, (FedoraLXC, Ubuntu))}
        if any((item.provider.cluster, item.vmid) in occupied for item in staging) or any(
                (provider.cluster, image.vmid) in occupied for provider in clusters for image in provider.templates):
            raise ConfigurationError("existing Proxmox guest ID is reserved")
        operator_key = None
        if plans or staging or any(isinstance(server, Guest) for server in servers):
            operator_key = public_key(key.read_text(encoding="utf-8").strip())
        hosts = {provider.alias: [] for provider in providers}
        for server, recipe in members:
            provider = server.provider
            if isinstance(server, Physical):
                hosts[provider.alias].append(Host(Machine(server.name, server.address, server.uuid), recipe))
                continue
            if not isinstance(server, Guest):
                continue
            subnet = network(provider.zones, server.zone, server.address)
            settings = provider.zones[server.zone]
            vm = VM(
                name=server.name, template=server.template, vmid=server.vmid,
                cores=server.cores, memory_mib=server.memory_mib, disk_gib=server.disk_gib,
                bridge=provider.bridge, address=f"{server.address}/{subnet.prefixlen}",
                vlan_id=settings["vlan_id"] if provider.tagged else None,
                gateway=settings["gateway"], dns=tuple(ips[name] for name in provider.resolvers),
                ssh_key=operator_key, external_scsi1=server.external_scsi1, cpu_model=server.cpu_model,
                boot_disk=provider.boot_disks.get(server.template.storage),
            )
            if not server.controller:
                if recipe.allocation is not None:
                    raise ConfigurationError("VM allocation is managed by Global Registry")
                cleanup = tuple(partial(item.before_release, recipe) for item in recipe.assignments if item.before_release)
                recipe = replace(recipe, allocation=partial(allocation_policy, server, before_release=cleanup))
            hosts[provider.alias].append(Host(vm, recipe))
        containers = {provider.alias: [] for provider in clusters}
        planned = {}
        for plan in plans:
            server, = (s for s in servers if s.name == plan.name)
            if (not isinstance(server, FedoraLXC) or plan.kind != "lxc" or server.name in planned
                    or (server.address, server.provider.cluster, server.zone, server.mac, server.vmid) !=
                    (plan.address, plan.scope, plan.zone, plan.mac, plan.vmid)):
                raise ConfigurationError("container differs from plan")
            planned[server.name] = server
            containers[server.provider.alias].append(server.allocation(ips, operator_key))
        for replacement in staging:
            if replacement.provider not in clusters:
                raise ConfigurationError("container has no declared provider")
            containers[replacement.provider.alias].append(replacement.allocation(servers, ips, operator_key))
        sites = []
        for provider in providers:
            if isinstance(provider, Cluster):
                provider = replace(provider, containers=tuple(containers[provider.alias]),
                                   container_allocation=partial(container_policy, planned))
            sites.append(replace(provider, hosts=tuple(hosts[provider.alias])))
        return Infrastructure(sites, atlas=ATLAS, secrets=lambda names: load_provider().get_many(names))
    except ConfigurationError:
        raise
    except (ValueError, OSError, TypeError, KeyError):
        raise ConfigurationError("check the site allocations and operator public key") from None


if __name__ == "__main__":
    from commands.provision import read_targets
    from inventories.default.hosts import inventory

    snapshot = read_inventory()
    inventory(snapshot.members, snapshot.devices, snapshot.aliases)
    build(snapshot)
    read_targets([server.name for server, _ in snapshot.members], snapshot=snapshot)
