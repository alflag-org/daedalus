"""One DNS role per host, with a direct SOA check before admission."""

from scripts.dns_probe import probe_dns, validate_zone

from .base import Service


def dns_service(*, recursive, probe_zone="srv.alflag.internal."):
    validate_zone(probe_zone)
    name = "dns-recursive" if recursive else "dns-authoritative"

    def verify(host):
        probe_dns(host.address, probe_zone, recursive=recursive)

    return Service(name, (name,), verify=verify)


DNS_AUTHORITATIVE = dns_service(recursive=False)
DNS_RECURSIVE = dns_service(recursive=True)


def check_assignment(recipe):
    roles = {"dns-recursive", "dns-authoritative"}.intersection(recipe.components)
    if len(roles) > 1:
        raise ValueError("choose one DNS role")
    if roles and not any(service.verify and roles.intersection(service.components) for service in recipe.services):
        raise ValueError("assign DNS with its SOA probe")
