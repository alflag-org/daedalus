"""Site network and membership data shared by Ansible and the Python recipes."""

from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network

ZONES = {
    "client": {"name": "CLIENT", "vlan_id": 100, "cidr": "10.10.0.0/24", "gateway": "10.10.0.1"},
    "mgmt": {"name": "MGMT", "vlan_id": 110, "cidr": "10.10.10.0/24", "gateway": "10.10.10.1"},
    "infra": {"name": "INFRA", "vlan_id": 120, "cidr": "10.10.20.0/22", "gateway": "10.10.20.1"},
    "dmz": {"name": "DMZ", "vlan_id": 130, "cidr": "10.10.30.0/24", "gateway": "10.10.30.1"},
    "transit": {"name": "TRANSIT", "vlan_id": 901, "cidr": "10.255.255.0/29"},
    "unused_native": {"name": "UNUSED_NATIVE", "vlan_id": 999},
}

# Keep the list of production resolvers independent of new service assignments.
RESOLVERS = ("dns-recursive01", "dns-recursive02")

@dataclass(frozen=True, kw_only=True)
class FedoraLXC:
    address: str
    zone: str
    vmid: int
    mac: str
    release: int


# Add a verified replacement here only at cutover.
FEDORA_LXC: dict[str, FedoraLXC] = {
    "connector01": FedoraLXC(
        address="10.10.20.41", zone="infra", vmid=139, mac="bc:24:11:d7:06:71", release=45,
    ),
    "connector02": FedoraLXC(
        address="10.10.20.42", zone="infra", vmid=138, mac="bc:24:11:e1:38:0d", release=45,
    ),
    "runner01": FedoraLXC(
        address="10.10.20.64", zone="infra", vmid=140, mac="bc:24:11:d5:ae:22", release=45,
    ),
    "dns-authoritative01": FedoraLXC(
        address="10.10.20.242", zone="infra", vmid=137, mac="bc:24:11:99:2d:2f", release=45,
    ),
    "dns-authoritative02": FedoraLXC(
        address="10.10.20.243", zone="infra", vmid=136, mac="bc:24:11:25:7d:dd", release=45,
    ),
    "dns-recursive01": FedoraLXC(
        address="10.10.20.240", zone="infra", vmid=135, mac="bc:24:11:17:7b:f5", release=45,
    ),
    "dns-recursive02": FedoraLXC(
        address="10.10.20.241", zone="infra", vmid=134, mac="bc:24:11:25:cc:d6", release=45,
    ),
}


# Existing hosts are configuration-only. A VM group grants no lifecycle authority.
UBUNTU = {
    "monitor01": ("10.10.10.250", "mgmt"),
    "app01": ("10.10.21.21", "infra"),
    "game-control01": ("10.10.20.63", "infra"),
    "mysql-shared01": ("10.10.20.221", "infra"),
    "mysql-shared02": ("10.10.20.222", "infra"),
    "workbench01": ("10.10.20.61", "infra"),
    "control01": ("10.10.20.62", "infra"),
}

GROUPS = {
    "platform_lxc": (
        "runner01", "dns-recursive01", "dns-recursive02", "dns-authoritative01",
        "dns-authoritative02", "connector01", "connector02",
    ),
    "platform_vm": (
        "monitor01", "app01", "game-control01",
        "control01", "mysql-shared01", "mysql-shared02",
        "workbench01",
    ),
    "control_plane_nodes": (
        "control01",
    ),
    "cloudflare_ssh_targets": (
        "connector01", "connector02", "workbench01", "control01",
        "mysql-shared01", "mysql-shared02", "dns-recursive01", "dns-recursive02",
        "dns-authoritative01", "dns-authoritative02",
    ),
    "svc_dns_recursive": (
        "dns-recursive01", "dns-recursive02",
    ),
    "svc_dns_authoritative": (
        "dns-authoritative01", "dns-authoritative02",
    ),
    "svc_connector": (
        "connector01", "connector02",
    ),
    "svc_workbench": (
        "workbench01",
    ),
    "svc_mysql": (
        "mysql-shared01", "mysql-shared02",
    ),
    "mysql_router_clients": (
        "workbench01", "control01",
    ),
    "web_hosts": (),
    "app_hosts": (
        "app01",
    ),
    "svc_yomiage": (
        "app01",
    ),
    "svc_gameap_panel": (
        "game-control01",
    ),
    "svc_github_runner": (
        "runner01",
    ),
    "svc_zabbix_server": (),
    "svc_zabbix_restored": (),
    "svc_zabbix_agent": (
        "app01", "connector01", "connector02", "control01",
        "dns-authoritative01", "dns-authoritative02", "dns-recursive01", "dns-recursive02",
        "game-control01", "mysql-shared01", "mysql-shared02",
        "runner01", "workbench01",
    ),
    "svc_zabbix_mysql": (
        "mysql-shared01", "mysql-shared02",
    ),
}

DEVICES = {
    "ix-a": {"ansible_host": "10.10.10.2", "ansible_user": "admin", "ansible_ssh_common_args": "-o HostKeyAlgorithms=+ssh-rsa"},
    "ix-b": {"ansible_host": "10.10.10.3", "ansible_user": "admin", "ansible_ssh_common_args": "-o HostKeyAlgorithms=+ssh-rsa"},
    "at-x510": {"ansible_host": "10.10.10.4", "ansible_user": "manager"},
}


def network(zone, address):
    if zone not in ("mgmt", "infra", "dmz"):
        raise ValueError("expected one managed network zone")
    subnet = IPv4Network(ZONES[zone]["cidr"])
    ip = IPv4Address(address)
    if ip not in subnet or ip in (subnet.network_address, subnet.broadcast_address, IPv4Address(ZONES[zone]["gateway"])):
        raise ValueError("address outside the usable network")
    return subnet
