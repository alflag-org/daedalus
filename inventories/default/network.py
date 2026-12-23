"""Site network data shared by Ansible and the Python recipes."""

from ipaddress import IPv4Address, IPv4Network

# The site assigns responsibilities to VLANs by name. Registry supplies their values.
ROUTED_ZONES = {"client", "mgmt", "infra", "dmz"}

# Keep the list of production resolvers independent of new service assignments.
RESOLVERS = ("dns-recursive01", "dns-recursive02")


def network(zones, zone, address):
    if zone not in ("mgmt", "infra", "dmz") or zone not in zones:
        raise ValueError("expected one managed network zone")
    subnet = IPv4Network(zones[zone]["cidr"])
    ip = IPv4Address(address)
    if ip not in subnet or ip in (subnet.network_address, subnet.broadcast_address, IPv4Address(zones[zone]["gateway"])):
        raise ValueError("address outside the usable network")
    return subnet
