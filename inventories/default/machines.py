"""Reviewed allocations. Importing this module never reads keys or contacts a provider."""

from dataclasses import dataclass
import re
from typing import ClassVar

from talos import BootDisk, Container, Template

from inventories.default.assignments import EXTRA_GROUPS
from inventories.default.components import COMPONENTS
from inventories.default.network import RESOLVERS, ROUTED_ZONES, network
from inventories.default.providers import NEW_CONTAINER, Cluster, Hardware

ATLAS = "/home/ops/.local/bin/atlas"
REGISTRY_URL = "https://registry.alflag.org"


GROUP_NAMES = EXTRA_GROUPS | {item.group for item in COMPONENTS.values() if item.group} | {
    "all", "default", "ungrouped", "localhost", "os_ubuntu", "control_plane_nodes",
    "platform_lxc", "platform_vm", "platform_physical", "provider_proxmox",
    "zabbix_remote_targets", "zabbix_network_devices", *ROUTED_ZONES,
}


@dataclass(frozen=True, kw_only=True)
class Server:
    platform: ClassVar[str]
    name: str
    address: str
    zone: str
    provider: Cluster | Hardware
    build_id: str | None = None
    build_family: str | None = None
    root_volume: str | None = None

    def __post_init__(self):
        if self.name in GROUP_NAMES or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", self.name):
            raise ValueError(f"invalid or reserved hostname: {self.name}")


@dataclass(frozen=True, kw_only=True)
class FedoraLXC(Server):
    platform = "lxc"
    provider: Cluster
    vmid: int
    mac: str
    release: int
    cores: int = 2
    memory_mib: int = 2048
    disk_gib: int = 10
    storage: str = "local-lvm"
    mounts: tuple = ()
    generation: str | None = None

    @property
    def template(self):
        return self.provider.container_template(self.release, self.generation)

    def allocation(self, ips, key):
        return container_allocation(self, ips, key, self.zone, self.release, self.name, self.mac)


def container_allocation(guest, ips, key, zone, release, exclude, mac, *, generation=None):
    provider = guest.provider
    if not provider.tagged:
        raise ValueError("container requires a VLAN-aware bridge")
    subnet = network(provider.zones, zone, guest.address)
    settings = provider.zones[zone]
    image = guest.template if isinstance(guest, FedoraLXC) else provider.container_template(release, generation)
    return Container(
        name=guest.name, vmid=guest.vmid, node=image.node, storage=guest.storage,
        template_storage=image.storage, image=image.name, mac=mac, mounts=getattr(guest, "mounts", ()),
        expected_root_volume=getattr(guest, "root_volume", None),
        cores=guest.cores, memory_mib=guest.memory_mib, disk_gib=guest.disk_gib,
        bridge=provider.bridge, vlan_id=settings["vlan_id"],
        address=f"{guest.address}/{subnet.prefixlen}", gateway=settings["gateway"],
        dns=tuple(ips[name] for name in provider.resolvers if name != exclude),
        ssh_key=key,
    )


@dataclass(frozen=True, kw_only=True)
class Ubuntu(Server):
    platform = "ubuntu"
    provider: Cluster
    vmid: int
    lxc: bool = False


@dataclass(frozen=True, kw_only=True)
class Guest(Server):
    platform = "vm"
    provider: Cluster
    template: Template
    vmid: int
    cores: int
    memory_mib: int
    disk_gib: int
    mac: str | None = None
    machine_id: str | None = None
    disks: tuple = ()
    boot_disk: BootDisk | None = None
    root_storage: str | None = None
    cpu_model: str | None = None
    controller: bool = False

    @property
    def storage(self):
        return self.template.storage if self.root_storage is None else self.root_storage


@dataclass(frozen=True, kw_only=True)
class Physical(Server):
    platform = "physical"
    provider: Hardware
    uuid: str
    release: int


@dataclass(frozen=True, kw_only=True)
class LXCReplacement:
    source: str
    address: str
    vmid: int
    provider: Cluster
    storage: str
    cores: int
    memory_mib: int
    disk_gib: int

    @property
    def name(self):
        return self.source + "-next"

    def allocation(self, servers, ips, key):
        source = next((s for s in servers if s.name == self.source), None)
        from inventories.default.recipes import IMPORTED_CONTAINERS, legacy_family

        if isinstance(source, Guest):
            family = legacy_family(source.name)
            if (source.provider != self.provider or source.build_id or family not in IMPORTED_CONTAINERS
                    or source.zone != "infra" or source.controller):
                raise ValueError("expected an imported infrastructure VM with a container recipe")
        elif not isinstance(source, Ubuntu) or not source.lxc:
            raise ValueError("expected a supported replacement source")
        if self.address in ips.values() or self.name in ips or self.name in GROUP_NAMES:
            raise ValueError("staging address or name already reserved")
        # The replacement needs the image that announces its key on the management console.
        generation = NEW_CONTAINER if isinstance(source, Guest) else None
        return container_allocation(self, ips, key, source.zone, 45, self.source, None, generation=generation)


def addresses(servers, devices):
    """Reserve addresses across the whole inventory, including unmanaged devices."""
    result = dict(devices)
    vmids = set()
    resolvers = set(RESOLVERS)
    for server in servers:
        if server.name in result:
            raise ValueError(f"duplicate inventory name: {server.name}")
        network(server.provider.zones, server.zone, server.address)
        resolvers.update(server.provider.resolvers)
        if isinstance(server.provider, Cluster):
            slot = server.provider.cluster, server.vmid
            if slot in vmids:
                raise ValueError(f"duplicate Proxmox ID: {server.provider.cluster}/{server.vmid}")
            vmids.add(slot)
        if isinstance(server, FedoraLXC) and not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", server.mac):
            raise ValueError(f"{server.name}: invalid container MAC address")
        result[server.name] = server.address
    if len(set(result.values())) != len(result) or not resolvers <= result.keys():
        raise ValueError("duplicate address or missing production resolver")
    return result
