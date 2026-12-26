"""ReplicaSet naming policy and controller-side bindings for Themis DNS."""

from ansible.errors import AnsibleFilterError
from themis.dns.nsd import converged_serial
from themis.dns.probe import ProbeError, verify_cnames


def mysql_role_dns_aliases(primary, secondary):
    if not primary or primary.rstrip(".").lower() == secondary.rstrip(".").lower():
        raise AnsibleFilterError("expected a primary and a distinct optional replica")
    return {"mysql-shared-primary": primary, "mysql-shared-replica": secondary or None}


def mysql_role_dns_converged_serial(values, records_need_update=False):
    try:
        return converged_serial(values, records_need_update)
    except ValueError as exc:
        raise AnsibleFilterError(str(exc)) from exc


def mysql_role_dns_verify_answers(addresses, zone, aliases, recursive, timeout, serial=None):
    try:
        verify_cnames(addresses, zone, aliases, recursive=recursive, timeout=timeout, serial=serial)
    except (ProbeError, ValueError) as exc:
        raise AnsibleFilterError(str(exc)) from exc
    return True


class FilterModule:
    def filters(self):
        return {
            "mysql_role_dns_aliases": mysql_role_dns_aliases,
            "mysql_role_dns_converged_serial": mysql_role_dns_converged_serial,
            "mysql_role_dns_verify_answers": mysql_role_dns_verify_answers,
        }
