"""Reviewed allocations. Importing this module never reads keys or contacts a provider."""

from dataclasses import dataclass
import re

from talos import Container, ProxmoxProvider, Template

from inventories.default.network import DEVICES, FEDORA_LXC, GROUPS, RESOLVERS, UBUNTU, ZONES, network
from inventories.default.recipes import DNSRecipe, StandardRecipe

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


@dataclass(frozen=True, kw_only=True)
class Server:
    name: str
    address: str
    zone: str
    groups: tuple[str, ...]
    recipe: StandardRecipe

    def __post_init__(self):
        forbidden = {
            "default", "all", "ungrouped", "os_ubuntu", "control_plane_nodes",
            "platform_lxc", "platform_vm", "platform_physical", "provider_proxmox",
            "zabbix_remote_targets", "zabbix_network_devices", "mgmt", "infra", "dmz",
        }
        if (not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", self.name)
                or self.name in {"localhost", *forbidden}
                or any(not re.fullmatch(r"[a-z][a-z0-9_]*", group) for group in self.groups)
                or forbidden.intersection(self.groups)):
            raise ValueError("invalid Fedora target or conflicting placement")
        mysql = {"svc_mysql", "mysql_router_clients", "svc_zabbix_mysql"}.intersection(self.groups)
        if mysql and (
            not isinstance(self, Guest) or self.zone != "infra" or self.cpu_model != "x86-64-v3"
            or self.template.release != 45 or self.recipe.on_create != "standby"
            or self.recipe.services or self.recipe.install_only
            or ("svc_mysql" in mysql) == ("mysql_router_clients" in mysql)
            or ("svc_zabbix_mysql" in mysql and "svc_mysql" not in mysql)
            or ("svc_mysql" in mysql and set(self.groups) - mysql - {"svc_zabbix_restored", "cloudflare_ssh_targets"})
        ):
            raise ValueError("MySQL requires dedicated Fedora 45 database VMs and separate x86-64-v3 clients")
        if "svc_zabbix_agent" in self.groups and not self.recipe.monitoring:
            raise ValueError("agent enrollment requires a monitoring adapter")
        if "svc_zabbix_restored" in self.groups and (
            not isinstance(self, Guest) or self.recipe.monitoring or self.recipe.on_create != "standby"
            or "svc_zabbix_agent" in self.groups
        ):
            raise ValueError("restore an existing agent only on a standby VM without enrollment")
        if "svc_zabbix_server" in self.groups and (
            not isinstance(self, Guest) or self.groups != ("svc_zabbix_server",)
            or self.zone != "infra" or self.recipe.services or self.recipe.monitoring
            or self.recipe.on_create != "standby"
        ):
            raise ValueError("A restored Zabbix server requires a dedicated infrastructure VM")
        if "svc_zabbix_recovery" in self.groups and (
            not isinstance(self, Guest) or self.groups != ("svc_zabbix_recovery",)
            or self.recipe.services or self.recipe.monitoring or self.recipe.on_create != "standby"
        ):
            raise ValueError("Zabbix recovery requires a dedicated standby VM without traffic or enrollment")
        if {"svc_gameap_daemon", "svc_gameap_panel"} <= set(self.groups):
            raise ValueError("GameAP Panel and Daemon require separate hosts")
        if self.recipe.install_only and (
            "svc_gameap_daemon" not in self.groups or self.recipe.services or self.recipe.on_create != "standby"
        ):
            raise ValueError("prepare the Daemon in standby without service bindings")
        dns = {"svc_dns_recursive", "svc_dns_authoritative"}.intersection(self.groups)
        if isinstance(self.recipe, DNSRecipe):
            expected = "svc_dns_recursive" if self.recipe.recursive else "svc_dns_authoritative"
            if dns != {expected}:
                raise ValueError("DNS acceptance check must match the assigned role")
        elif dns:
            raise ValueError("DNS hosts require a DNS recipe")


@dataclass(frozen=True, kw_only=True)
class Guest(Server):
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
    uuid: str
    release: int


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

    def allocation(self, ips, key):
        if self.source not in GROUPS["platform_lxc"] or self.source not in UBUNTU:
            raise ValueError("expected an existing Ubuntu container")
        zone = UBUNTU[self.source][1]
        subnet = network(zone, self.address)
        if self.address in ips.values() or self.name in ips or self.name in GROUPS:
            raise ValueError("staging address or name already reserved")
        return Container(
            name=self.name, vmid=self.vmid, node=self.node, storage=self.storage,
            template_storage=self.template_storage, cores=self.cores, memory_mib=self.memory_mib,
            disk_gib=self.disk_gib, bridge=self.bridge, vlan_id=ZONES[zone]["vlan_id"],
            address=f"{self.address}/{subnet.prefixlen}", gateway=ZONES[zone]["gateway"],
            dns=tuple(ips[name] for name in RESOLVERS if name != self.source), ssh_key=key,
            archive=f"/var/tmp/daedalus-fedora45-{self.archive_sha256[:12]}.tar.gz", sha256=self.archive_sha256,
        )


# Staging allocations never join Ansible groups or production service discovery.
STAGING: tuple[LXCReplacement, ...] = ()


PROVIDERS = (PROXMOX,)
SERVERS: tuple[Guest | Physical, ...] = (
    Guest(
        name="control01", address="10.10.20.62", zone="infra", controller=True,
        groups=("mysql_router_clients", "svc_zabbix_restored", "cloudflare_ssh_targets"),
        recipe=StandardRecipe(services={}),
        provider=PROXMOX, template=FEDORA, vmid=146, bridge="vmbr0", tagged=True,
        cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
    ),
    Guest(
        name="mysql-shared01", address="10.10.20.221", zone="infra",
        groups=("svc_mysql", "svc_zabbix_mysql", "svc_zabbix_restored", "cloudflare_ssh_targets"),
        recipe=StandardRecipe(services={}),
        provider=PROXMOX, template=FEDORA, vmid=144, bridge="vmbr0", tagged=True,
        cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
    ),
    Guest(
        name="mysql-shared02", address="10.10.20.222", zone="infra",
        groups=("svc_mysql", "svc_zabbix_mysql", "svc_zabbix_restored", "cloudflare_ssh_targets"),
        recipe=StandardRecipe(services={}),
        provider=PROXMOX, template=FEDORA, vmid=145, bridge="vmbr0", tagged=True,
        cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
    ),
    Guest(
        name="app01", address="10.10.21.21", zone="infra",
        groups=("app_hosts", "svc_yomiage", "svc_zabbix_restored"),
        recipe=StandardRecipe(services={}),
        provider=PROXMOX, template=FEDORA, vmid=142, bridge="vmbr0", tagged=True,
        cores=2, memory_mib=1024, disk_gib=30,
    ),
    Guest(
        name="game-control01", address="10.10.20.63", zone="infra",
        groups=("svc_gameap_panel", "svc_zabbix_restored"),
        recipe=StandardRecipe(services={}),
        provider=PROXMOX, template=FEDORA, vmid=141, bridge="vmbr0", tagged=True,
        cores=2, memory_mib=2048, disk_gib=30,
    ),
    Guest(
        name="game-node01", address="10.10.20.65", zone="infra", groups=("svc_gameap_daemon", "svc_zabbix_restored"),
        recipe=StandardRecipe(services={}, install_only=True),
        provider=PROXMOX, template=FEDORA, vmid=132, bridge="vmbr0", tagged=True,
        cores=4, memory_mib=8192, disk_gib=20,
    ),
    Guest(
        name="monitor02", address="10.10.20.250", zone="infra", groups=("svc_zabbix_server",),
        recipe=StandardRecipe(services={}),
        provider=PROXMOX, template=FEDORA, vmid=133, bridge="vmbr0", tagged=True,
        cores=4, memory_mib=4096, disk_gib=50,
    ),
)


def addresses(servers):
    """Reserve addresses across the whole inventory, including unmanaged devices."""
    result = {name: values["ansible_host"] for name, values in DEVICES.items()}
    for name, (address, zone) in UBUNTU.items():
        network(zone, address)
        if name in result:
            raise ValueError("duplicate inventory name")
        result[name] = address
    vmids = {s.vmid for s in servers if isinstance(s, Guest)}
    for name, ct in FEDORA_LXC.items():
        network(ct.zone, ct.address)
        if (name in result or name not in GROUPS.get("platform_lxc", ()) or name in GROUPS.get("platform_vm", ())
                or ct.vmid in vmids or not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", ct.mac)):
            raise ValueError("invalid or conflicting container")
        vmids.add(ct.vmid)
        result[name] = ct.address
    group_names = set(GROUPS).union(*(server.groups for server in servers))
    for server in servers:
        if server.name in result:
            raise ValueError("duplicate inventory name")
        network(server.zone, server.address)
        result[server.name] = server.address
    if result.keys() & group_names:
        raise ValueError("a host cannot also be a group")
    if len(set(result.values())) != len(result) or not set(RESOLVERS) <= result.keys():
        raise ValueError("duplicate address or missing production resolver")
    return result
