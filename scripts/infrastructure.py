"""Join reviewed site allocations to the Talos lifecycle library."""

from dataclasses import replace
from functools import partial
from pathlib import Path

from atlas_core import get_paths
from atlas_core.secrets import load_provider
from talos import VM, ConfigurationError, Host, Infrastructure, Machine, public_key

from inventories.default.machines import ATLAS, FedoraLXC, Guest, Physical, Ubuntu, addresses
from inventories.default.network import network
from inventories.default.placements import STAGING
from inventories.default.providers import PROVIDERS, Cluster
from inventories.default.recipes import members
from scripts.global_registry import allocation_policy, read_placements

LOCK = get_paths().var / "daedalus.lock"
OPERATOR_KEY = Path.home() / ".ssh/infra.pub"


def build(placements=None):
    selected = members(read_placements() if placements is None else placements)
    return infrastructure(PROVIDERS.values(), selected, OPERATOR_KEY, staging=STAGING)


def build_host_operations(action, host):
    # Validate all reservations before excluding the controller from power operations.
    placements = read_placements(action=action, target=host)
    selected = members(placements)
    site = infrastructure(PROVIDERS.values(), selected, OPERATOR_KEY, staging=STAGING)
    return host_operations(site, selected)


def host_operations(site, selected):
    controllers = {server.name for server, _ in selected if isinstance(server, Guest) and server.controller}
    providers = [
        replace(provider, hosts=tuple(host for host in provider.hosts if host.machine.name not in controllers))
        for provider in site.providers.values()
    ]
    return Infrastructure(providers, atlas=site.atlas, secrets=site.secrets)


def infrastructure(providers, members, key, *, staging=()):
    try:
        clusters = [provider for provider in providers if isinstance(provider, Cluster)]
        if any(p.hosts for p in providers) or any(p.containers for p in clusters):
            raise ConfigurationError("assign hosts through the shared inventory")
        servers = [server for server, _ in members]
        if any(server.provider not in providers for server in servers):
            raise ConfigurationError("machine has no declared provider")
        ips = addresses(servers)
        # Existing containers and Ubuntu guests never enter Talos' list of power targets.
        occupied = {(s.provider.cluster, s.vmid) for s in servers if isinstance(s, (FedoraLXC, Ubuntu))}
        if any((item.provider.cluster, item.vmid) in occupied for item in staging) or any(
                (provider.cluster, image.vmid) in occupied for provider in clusters for image in provider.templates):
            raise ConfigurationError("existing Proxmox guest ID is reserved")
        operator_key = None
        if staging or any(isinstance(server, Guest) for server in servers):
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
            )
            if not server.controller:
                if recipe.allocation is not None:
                    raise ConfigurationError("VM allocation is managed by Global Registry")
                recipe = replace(recipe, allocation=partial(allocation_policy, server))
            hosts[provider.alias].append(Host(vm, recipe))
        containers = {provider.alias: [] for provider in clusters}
        for replacement in staging:
            if replacement.provider not in clusters:
                raise ConfigurationError("container has no declared provider")
            containers[replacement.provider.alias].append(replacement.allocation(servers, ips, operator_key))
        sites = []
        for provider in providers:
            if isinstance(provider, Cluster):
                provider = replace(provider, containers=tuple(containers[provider.alias]))
            sites.append(replace(provider, hosts=tuple(hosts[provider.alias])))
        return Infrastructure(sites, atlas=ATLAS, secrets=lambda names: load_provider().get_many(names))
    except ConfigurationError:
        raise
    except (ValueError, OSError, TypeError, KeyError):
        raise ConfigurationError("check the site allocations and operator public key") from None


if __name__ == "__main__":
    from commands.provision import read_targets
    from inventories.default.hosts import inventory

    placements = read_placements()
    selected = members(placements)
    inventory(selected)
    build(placements)
    read_targets([server.name for server, _ in selected], placements=placements)
