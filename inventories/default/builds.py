"""Approved provisioning scopes. Existing members keep their registered placement."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    kind: str
    scope: str = "kng01-pve"
    zone: str = "infra"
    minimum_serial: int | None = None
    pool: tuple[str, str] | None = None


# Review retired numbers before setting each production floor. The automatic
# pool must exclude static devices and DHCP. Never infer it from an entire VLAN.
INFRA_POOL = ("10.10.21.32", "10.10.21.63")
CHECK_POOL = ("10.10.20.231", "10.10.20.232")
FAMILIES = {
    "app": Policy("qemu"),
    "web-mcplay": Policy("lxc", minimum_serial=0, pool=INFRA_POOL),
    "log": Policy("qemu"),
    "dns-recursive": Policy("lxc"),
    "dns-authoritative": Policy("lxc"),
    "check-vm": Policy("qemu", minimum_serial=0, pool=CHECK_POOL),
    "check-lxc": Policy("lxc", minimum_serial=0, pool=CHECK_POOL),
}
