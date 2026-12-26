"""One DNS role per host, with a direct SOA check before admission."""

import re

from talos import ConfigurationError, OperationError
from themis.dns.probe import ProbeError, probe_soa

from .base import Assignment


def dns_assignment(*, recursive, probe_zone="srv.alflag.internal."):
    if (
        not isinstance(probe_zone, str)
        or not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+", probe_zone)
        or len(probe_zone) > 254
    ):
        raise ConfigurationError("expected an absolute DNS probe zone")
    name = "dns-recursive" if recursive else "dns-authoritative"

    def verify(host):
        try:
            probe_soa(host.address, probe_zone, recursive=recursive)
        except ProbeError as exc:
            raise OperationError(str(exc)) from exc

    return Assignment(name, (name,), verify=verify)


DNS_AUTHORITATIVE = dns_assignment(recursive=False)
DNS_RECURSIVE = dns_assignment(recursive=True)


def check_assignment(recipe):
    roles = {"dns-recursive", "dns-authoritative"}.intersection(recipe.components)
    if len(roles) > 1:
        raise ValueError("choose one DNS role")
    if roles and not any(item.verify and roles.intersection(item.components) for item in recipe.assignments):
        raise ValueError("assign DNS with its SOA probe")
