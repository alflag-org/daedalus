"""Verify authoritative or recursive service directly on the selected member."""

import re

from talos import ConfigurationError, OperationError


def validate_zone(value):
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+", value)
        or len(value) > 254
    ):
        raise ConfigurationError("expected an absolute DNS probe zone")


def probe_dns(address, zone, *, recursive):
    """Query this member directly. A successful UDP exchange can carry SERVFAIL."""
    import dns.exception
    import dns.flags
    import dns.message
    import dns.query
    import dns.rcode
    import dns.rdatatype

    query = dns.message.make_query(zone, "SOA", flags=dns.flags.RD if recursive else 0)
    try:
        reply, _ = dns.query.udp_with_fallback(query, address, timeout=5)
    except (OSError, dns.exception.DNSException):
        raise OperationError("DNS member query failed") from None
    required = dns.flags.RA if recursive else dns.flags.AA
    if (
        reply.rcode() != dns.rcode.NOERROR
        or not reply.flags & required
        or not any(
            rr.name == query.question[0].name and rr.rdtype == dns.rdatatype.SOA
            for rr in reply.answer
        )
    ):
        raise OperationError("DNS member did not return the required SOA answer")
