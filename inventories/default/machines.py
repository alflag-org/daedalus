"""Reviewed allocations. Importing this module never reads keys or contacts a provider."""

from dataclasses import dataclass
import re
from typing import ClassVar

from talos import Container, ProxmoxProvider, Template

from inventories.default.components import COMPONENTS, Recipe
from inventories.default.network import DEVICES, RESOLVERS, ZONES, network

ATLAS = "/home/ops/.local/bin/atlas"
REGISTRY_URL = "https://registry.alflag.org"


# SHA-256 from the signed Fedora Cloud x86_64 CHECKSUM.
def fedora45(*, node, storage, import_storage, vmid):
    return Template(
        name="fedora-45-1-4", release=45, build="1.4",
        sha256="50bdc5e70f6a24f540932d15411c1c6ae9fcfa40fb990d876d83c5cc823b2ad0",
        node=node, storage=storage, import_storage=import_storage, vmid=vmid,
    )


FEDORA = fedora45(node="kng01-pve01", storage="local-lvm", import_storage="local", vmid=9002)
PROXMOX = ProxmoxProvider(
    alias="proxmox", cluster="kng01-pve", url="https://proxmox.access.internal:8006",
    tls_server_name="proxmox.alflag.org", templates=(FEDORA,),
)
PROVIDERS = (PROXMOX,)
OPERATION_GROUPS = {
    "cloudflare_ssh_targets", "mysql_router_clients", "svc_mysql", "svc_zabbix_mysql",
    "svc_gameap_panel", "svc_workbench",
}
GROUP_NAMES = OPERATION_GROUPS | {item.group for item in COMPONENTS.values() if item.group} | {
    "all", "default", "ungrouped", "localhost", "os_ubuntu", "control_plane_nodes",
    "platform_lxc", "platform_vm", "platform_physical", "provider_proxmox",
    "zabbix_remote_targets", "zabbix_network_devices", *ZONES,
}


@dataclass(frozen=True, kw_only=True)
class Server:
    platform: ClassVar[str]
    name: str
    address: str
    zone: str

    def __post_init__(self):
        if self.name in GROUP_NAMES or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", self.name):
            raise ValueError(f"invalid or reserved hostname: {self.name}")


@dataclass(frozen=True, kw_only=True)
class FedoraLXC(Server):
    platform = "lxc"
    vmid: int
    mac: str
    release: int


@dataclass(frozen=True, kw_only=True)
class Ubuntu(Server):
    platform = "ubuntu"
    lxc: bool = False


@dataclass(frozen=True, kw_only=True)
class Guest(Server):
    platform = "vm"
    provider: ProxmoxProvider
    template: Template
    vmid: int
    cores: int
    memory_mib: int
    disk_gib: int
    bridge: str
    tagged: bool = False
    external_scsi1: str | None = None
    cpu_model: str | None = None
    controller: bool = False


@dataclass(frozen=True, kw_only=True)
class Physical(Server):
    platform = "physical"
    uuid: str
    release: int


@dataclass(frozen=True, kw_only=True)
class Service:
    name: str
    recipe: Recipe
    members: tuple[Server, ...]
    operation_groups: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.members:
            raise ValueError(f"{self.name}: expected at least one member")
        if not set(self.operation_groups) <= OPERATION_GROUPS:
            raise ValueError(f"{self.name}: assign services through recipe components")
        for server in self.members:
            self.check_placement(server)

    def check_placement(self, server):
        steps = self.recipe.components
        for step in steps:
            if server.platform not in COMPONENTS[step].platforms:
                raise ValueError(f"{server.name}: {step} is not supported on {server.platform}")
        if "gameap-daemon" in steps and "svc_gameap_panel" in self.groups(server):
            raise ValueError("GameAP Panel and Daemon require separate hosts")
        if isinstance(server, Ubuntu):
            return
        if "monitoring" in steps and not self.recipe.monitoring:
            raise ValueError("agent enrollment requires a monitoring adapter")
        if "zabbix-server" in steps or "zabbix-recovery" in steps:
            if server.zone != "infra" or len(steps) != 2 or self.operation_groups:
                raise ValueError("Zabbix requires a dedicated infrastructure VM")
            if self.recipe.services or self.recipe.monitoring or self.recipe.on_create != "standby":
                raise ValueError("restore Zabbix in standby without traffic or enrollment")
        if set(self.operation_groups) & {"svc_mysql", "mysql_router_clients", "svc_zabbix_mysql"}:
            self.check_database_placement(server)

    def check_database_placement(self, server):
        if (not isinstance(server, Guest) or server.zone != "infra" or server.cpu_model != "x86-64-v3"
                or server.template.release != 45 or self.recipe.on_create != "standby"
                or self.recipe.services or self.recipe.install_only):
            raise ValueError("MySQL requires Fedora 45 infrastructure VMs with x86-64-v3")
        groups = set(self.operation_groups)
        if "svc_mysql" in groups:
            if (set(self.recipe.components) - {"foundation", "restored-agent"}
                    or groups - {"svc_mysql", "svc_zabbix_mysql", "cloudflare_ssh_targets"}):
                raise ValueError("MySQL requires dedicated database VMs and separate clients")
        elif "svc_zabbix_mysql" in groups:
            raise ValueError("MySQL monitoring requires a database VM")

    def groups(self, server):
        groups = list(self.operation_groups)
        for step in self.recipe.components:
            group = COMPONENTS[step].group
            if step == "restored-agent" and isinstance(server, FedoraLXC):
                # The replacement operation only targets VMs in svc_zabbix_restored.
                group = "svc_zabbix_agent"
            if group:
                groups.append(group)
        return groups


def allocations(services):
    if len({service.name for service in services}) != len(services):
        raise ValueError("duplicate service name")
    return [(server, service) for service in services for server in service.members]


@dataclass(frozen=True, kw_only=True)
class LXCReplacement:
    source: str
    address: str
    vmid: int
    provider: ProxmoxProvider
    node: str
    bridge: str
    storage: str
    template_storage: str
    cores: int
    memory_mib: int
    disk_gib: int
    archive_sha256: str = "7d9d5454e4bebc742f4f417c05b98869047eca9614fbaebf648c7855e387bddc"

    @property
    def name(self):
        return self.source + "-next"

    def allocation(self, servers, ips, key):
        source = next((s for s in servers if s.name == self.source), None)
        if not isinstance(source, Ubuntu) or not source.lxc:
            raise ValueError("expected an existing Ubuntu container")
        zone = source.zone
        subnet = network(zone, self.address)
        if self.address in ips.values() or self.name in ips or self.name in GROUP_NAMES:
            raise ValueError("staging address or name already reserved")
        return Container(
            name=self.name, vmid=self.vmid, node=self.node, storage=self.storage,
            template_storage=self.template_storage, cores=self.cores, memory_mib=self.memory_mib,
            disk_gib=self.disk_gib, bridge=self.bridge, vlan_id=ZONES[zone]["vlan_id"],
            address=f"{self.address}/{subnet.prefixlen}", gateway=ZONES[zone]["gateway"],
            dns=tuple(ips[name] for name in RESOLVERS if name != self.source), ssh_key=key,
            archive=f"/var/tmp/daedalus-fedora45-{self.archive_sha256[:12]}.tar.gz", sha256=self.archive_sha256,
        )


def addresses(servers):
    """Reserve addresses across the whole inventory, including unmanaged devices."""
    result = {name: values["ansible_host"] for name, values in DEVICES.items()}
    vmids = set()
    for server in servers:
        if server.name in result:
            raise ValueError(f"duplicate inventory name: {server.name}")
        network(server.zone, server.address)
        if isinstance(server, (Guest, FedoraLXC)):
            if server.vmid in vmids:
                raise ValueError(f"duplicate Proxmox ID: {server.vmid}")
            vmids.add(server.vmid)
        if isinstance(server, FedoraLXC) and not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", server.mac):
            raise ValueError(f"{server.name}: invalid container MAC address")
        result[server.name] = server.address
    if len(set(result.values())) != len(result) or not set(RESOLVERS) <= result.keys():
        raise ValueError("duplicate address or missing production resolver")
    return result
