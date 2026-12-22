"""Join reviewed site allocations to the Talos lifecycle library."""

from dataclasses import replace
from functools import partial
from pathlib import Path

from atlas_core import get_paths
from atlas_core.secrets import load_provider
from talos import (
    VM, ConfigurationError, Host, Infrastructure, Machine, ManagedProvider, public_key,
)

from inventories.default.machines import ATLAS, FedoraLXC, Guest, Physical, PROVIDERS, Ubuntu, addresses
from inventories.default.network import RESOLVERS, ZONES, network
from inventories.default.placements import STAGING
from inventories.default.recipes import members
from scripts.global_registry import allocation_policy, read_placements

LOCK = get_paths().var / "daedalus.lock"
OPERATOR_KEY = Path.home() / ".ssh/infra.pub"


def build(placements=None):
    selected = members(read_placements() if placements is None else placements)
    return infrastructure(PROVIDERS, selected, OPERATOR_KEY, staging=STAGING)


def build_host_operations(action, host):
    # Validate all reservations before excluding the controller from power operations.
    placements = read_placements(action=action, target=host)
    selected = members(placements)
    site = infrastructure(PROVIDERS, selected, OPERATOR_KEY, staging=STAGING)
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
        if any(provider.hosts or provider.containers for provider in providers):
            raise ConfigurationError("assign hosts through the shared inventory")
        servers = [server for server, _ in members]
        ips = addresses(servers)
        occupied = {ct.vmid for ct in servers if isinstance(ct, FedoraLXC)}
        if any(item.vmid in occupied for item in staging) or any(
                image.vmid in occupied for provider in providers for image in provider.templates):
            raise ConfigurationError("existing container CTID is reserved")
        dns = tuple(ips[name] for name in RESOLVERS)
        operator_key = None
        if staging or any(isinstance(server, Guest) for server in servers):
            operator_key = public_key(key.read_text(encoding="utf-8").strip())
        vms = {provider.alias: [] for provider in providers}
        physical = []
        for server, recipe in members:
            if isinstance(server, (FedoraLXC, Ubuntu)):
                continue
            if isinstance(server, Physical):
                machine = Machine(server.name, server.address, server.uuid)
                physical.append(Host(machine, recipe))
                continue
            if not isinstance(server, Guest) or server.provider not in providers:
                raise ConfigurationError("guest has no declared provider")
            subnet = network(server.zone, server.address)
            vm = VM(
                name=server.name, template=server.template, vmid=server.vmid,
                cores=server.cores, memory_mib=server.memory_mib, disk_gib=server.disk_gib,
                bridge=server.bridge, address=f"{server.address}/{subnet.prefixlen}",
                vlan_id=ZONES[server.zone]["vlan_id"] if server.tagged else None,
                gateway=ZONES[server.zone]["gateway"], dns=dns, ssh_key=operator_key,
                external_scsi1=server.external_scsi1, cpu_model=server.cpu_model,
            )
            if not server.controller:
                if recipe.allocation is not None:
                    raise ConfigurationError("VM allocation is managed by Global Registry")
                recipe = replace(recipe, allocation=partial(allocation_policy, server))
            vms[server.provider.alias].append(Host(vm, recipe))
        containers = {provider.alias: [] for provider in providers}
        for replacement in staging:
            if replacement.provider not in providers:
                raise ConfigurationError("container has no declared provider")
            containers[replacement.provider.alias].append(replacement.allocation(servers, ips, operator_key))
        sites = [
            replace(provider, hosts=tuple(vms[provider.alias]), containers=tuple(containers[provider.alias]))
            for provider in providers
        ]
        if physical:
            sites.append(ManagedProvider(alias="physical", hosts=tuple(physical)))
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
