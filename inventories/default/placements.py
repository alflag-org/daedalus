"""Combine Registry identities with the construction settings of a host family."""

from dataclasses import dataclass
from uuid import UUID

from inventories.default.machines import (
    FEDORA, PROXMOX, FedoraLXC, Guest, LXCReplacement, Physical, Ubuntu,
)


@dataclass(frozen=True)
class Placement:
    name: str
    address: str
    vmid: int | None = None
    kind: str = "qemu"
    mac: str | None = None
    uuid: str | None = None


# Only explicit create can use a placement before the VM is registered.
PLANNED: tuple[Placement, ...] = ()
STAGING: tuple[LXCReplacement, ...] = ()


def vm(*, cores, memory_mib, disk_gib, cpu_model=None, controller=False, zone="infra",
       provider=PROXMOX, template=FEDORA, bridge="vmbr0", tagged=True, external_scsi1=None):
    def build(host):
        if host.kind != "qemu" or not host.vmid:
            raise ValueError(f"{host.name}: expected a QEMU VM")
        return Guest(
            name=host.name, address=host.address, vmid=host.vmid, zone=zone,
            provider=provider, template=template, bridge=bridge, tagged=tagged,
            cores=cores, memory_mib=memory_mib, disk_gib=disk_gib, cpu_model=cpu_model,
            controller=controller, external_scsi1=external_scsi1,
        )
    return build


def container(host):
    if host.kind != "lxc" or not host.vmid or not host.mac:
        raise ValueError(f"{host.name}: expected a container with a registered MAC")
    return FedoraLXC(name=host.name, address=host.address, zone="infra", vmid=host.vmid,
                     mac=host.mac, release=45)


def ubuntu(host):
    if host.kind not in ("lxc", "qemu"):
        raise ValueError(f"{host.name}: expected a preinstalled guest")
    return Ubuntu(name=host.name, address=host.address, zone="infra", lxc=host.kind == "lxc")


def physical(host):
    if host.kind != "physical" or not host.uuid or not UUID(host.uuid).int:
        raise ValueError(f"{host.name}: expected a physical machine with a registered UUID")
    return Physical(name=host.name, address=host.address, zone="infra", uuid=host.uuid, release=45)
