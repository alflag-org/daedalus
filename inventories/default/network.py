"""Site network data shared by Ansible and the Python recipes."""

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


DEVICES = {
    "ix-a": {"ansible_host": "10.10.10.2", "ansible_user": "admin", "ansible_ssh_common_args": "-o HostKeyAlgorithms=+ssh-rsa"},
    "ix-b": {"ansible_host": "10.10.10.3", "ansible_user": "admin", "ansible_ssh_common_args": "-o HostKeyAlgorithms=+ssh-rsa"},
    "at-x510": {"ansible_host": "10.10.10.4", "ansible_user": "manager"},
}


def network(zones, zone, address):
    if zone not in ("mgmt", "infra", "dmz") or zone not in zones:
        raise ValueError("expected one managed network zone")
    subnet = IPv4Network(zones[zone]["cidr"])
    ip = IPv4Address(address)
    if ip not in subnet or ip in (subnet.network_address, subnet.broadcast_address, IPv4Address(zones[zone]["gateway"])):
        raise ValueError("address outside the usable network")
    return subnet
