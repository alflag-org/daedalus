"""Join reviewed site allocations to the Talos lifecycle library."""

from dataclasses import replace
from pathlib import Path

from atlas_core import get_paths
from atlas_core.secrets import load_provider
from talos import (
    VM, ConfigurationError, Host, Infrastructure, Machine, ManagedProvider, public_key,
)

from inventories.default.machines import ATLAS, Guest, Physical, PROVIDERS, SERVERS, addresses
from inventories.default.network import RESOLVERS, ZONES, network

LOCK = get_paths().var / "daedalus.lock"


def build():
    key = Path.home() / ".ssh/infra.pub"
    return infrastructure(PROVIDERS, SERVERS, key)


def infrastructure(providers, servers, key):
    try:
        if any(provider.hosts for provider in providers):
            raise ConfigurationError("assign hosts through the shared inventory")
        ips = addresses(servers)
        dns = tuple(ips[name] for name in RESOLVERS)
        operator_key = None
        vms = {provider.alias: [] for provider in providers}
        physical = []
        for server in servers:
            if isinstance(server, Physical):
                machine = Machine(server.name, server.address, server.uuid)
                physical.append(Host(machine, server.recipe))
                continue
            if not isinstance(server, Guest) or server.provider not in providers:
                raise ConfigurationError("guest has no declared provider")
            if operator_key is None:
                operator_key = public_key(key.read_text(encoding="utf-8").strip())
            subnet = network(server.zone, server.address)
            vm = VM(
                name=server.name, template=server.template, vmid=server.vmid,
                cores=server.cores, memory_mib=server.memory_mib, disk_gib=server.disk_gib,
                bridge=server.bridge, address=f"{server.address}/{subnet.prefixlen}",
                vlan_id=ZONES[server.zone]["vlan_id"] if server.tagged else None,
                gateway=ZONES[server.zone]["gateway"], dns=dns, ssh_key=operator_key,
                external_scsi1=server.external_scsi1,
            )
            vms[server.provider.alias].append(Host(vm, server.recipe))
        sites = [replace(provider, hosts=tuple(vms[provider.alias])) for provider in providers]
        if physical:
            sites.append(ManagedProvider(alias="physical", hosts=tuple(physical)))
        return Infrastructure(sites, atlas=ATLAS, secrets=lambda names: load_provider().get_many(names))
    except ConfigurationError:
        raise
    except (ValueError, OSError, TypeError, KeyError):
        raise ConfigurationError("check the site allocations and operator public key") from None


if __name__ == "__main__":
    from commands.provision import read_target
    from inventories.default.hosts import inventory

    inventory(SERVERS)
    build()
    for server in SERVERS:
        read_target(server.name)
