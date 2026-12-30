"""Keep collection separate from forwarding and require a local receiver."""

from ipaddress import IPv4Address, IPv4Network

from scripts.vector import enroll_collector, register_sender, retire_sender

from .base import Assignment


VECTOR_AGENT = Assignment(
    "vector-agent", ("vector-agent",), after_configure=register_sender, before_release=retire_sender,
)
VECTOR_AGGREGATOR = Assignment("vector-aggregator", ("vector-aggregator",), after_configure=enroll_collector)


def check_assignment(recipe):
    steps = recipe.service_components
    if "vector-aggregator" in steps and (
        steps != {"vector-aggregator", "collector-monitoring"} or recipe.extra_groups
        or recipe.routes or recipe.monitoring or recipe.on_create != "standby"
    ):
        raise ValueError("a collector requires a dedicated monitored guest without forwarding")
    if "collector-monitoring" in steps and "vector-aggregator" not in steps:
        raise ValueError("collector monitoring requires an aggregator")


def check_placement(recipe, server):
    if "vector-aggregator" in recipe.components and server.zone != "infra":
        raise ValueError("collectors require the infrastructure network")


def collector_for(server, members):
    matches = [peer for peer, recipe in members if peer.provider.location == server.provider.location
               and "vector-aggregator" in recipe.components]
    if len(matches) != 1:
        raise ValueError("expected exactly one Vector collector in the host location")
    return matches[0]


def receiver_port(server):
    # The native source authenticates TLS but VRL cannot see the peer.
    # Reserve disjoint /21 slots for the managed networks, keeping the live
    # KANAGAWA01 ports and never renumbering peers on membership changes.
    subnet = IPv4Network(server.provider.zones[server.zone]["cidr"])
    address = IPv4Address(server.address)
    if subnet.prefixlen < 21 or address not in subnet:
        raise ValueError("Vector receiver requires one /21 or smaller subnet per zone")
    slot = {"mgmt": 1, "infra": 2, "dmz": 3}[server.zone]
    return 16000 + slot * 2048 + int(address) % 2048
