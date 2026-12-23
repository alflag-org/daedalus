"""Keep collection separate from forwarding and require a local receiver."""

from ipaddress import IPv4Address

from .base import Assignment


VECTOR_AGENT = Assignment("vector-agent", ("vector-agent",))
VECTOR_AGGREGATOR = Assignment("vector-aggregator", ("vector-aggregator",))


def check_assignment(recipe):
    steps = recipe.service_components
    if "vector-aggregator" in steps and (
        steps != {"vector-aggregator", "collector-monitoring"} or recipe.extra_groups
        or recipe.routes or recipe.monitoring or recipe.on_create != "standby"
    ):
        raise ValueError("a collector requires a dedicated monitored VM without forwarding")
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


def receiver_port(address):
    # Native Vector sources authenticate TLS but do not expose the peer to VRL.
    # Keep the private listener stable when another agent joins or leaves.
    return 16000 + int(IPv4Address(address)) % 8192
