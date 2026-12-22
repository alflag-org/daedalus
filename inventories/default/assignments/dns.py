"""One DNS role per host, with a direct SOA check before admission."""

from scripts.dns_probe import probe_dns, validate_zone

from .base import Assignment


def dns_assignment(*, recursive, probe_zone="srv.alflag.internal."):
    validate_zone(probe_zone)
    name = "dns-recursive" if recursive else "dns-authoritative"

    def verify(host):
        probe_dns(host.address, probe_zone, recursive=recursive)

    return Assignment(name, (name,), verify=verify)


DNS_AUTHORITATIVE = dns_assignment(recursive=False)
DNS_RECURSIVE = dns_assignment(recursive=True)


def check_assignment(recipe):
    roles = {"dns-recursive", "dns-authoritative"}.intersection(recipe.components)
    if len(roles) > 1:
        raise ValueError("choose one DNS role")
    if roles and not any(item.verify and roles.intersection(item.components) for item in recipe.assignments):
        raise ValueError("assign DNS with its SOA probe")
