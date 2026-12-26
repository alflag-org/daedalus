"""Approved provisioning scopes. Existing members keep their registered placement."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    kind: str
    scope: str = "kng01-pve"
    zone: str = "infra"
    minimum_serial: int | None = None


# Review retired numbers before setting each production floor. The automatic
# pool must exclude static devices and DHCP. Never infer it from an entire VLAN.
FAMILIES = {
    "app": Policy("qemu"),
    "log": Policy("qemu"),
    "dns-recursive": Policy("lxc"),
    "dns-authoritative": Policy("lxc"),
    "check-vm": Policy("qemu", minimum_serial=0),
    "check-lxc": Policy("lxc", minimum_serial=0),
}

# (provider scope, zone) -> inclusive IPv4 range within the Registry prefix.
POOLS: dict[tuple[str, str], tuple[str, str]] = {}
