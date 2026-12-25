"""Combine Registry identities with the construction settings of a host family."""

from dataclasses import dataclass, field
from uuid import UUID

from inventories.default.machines import FedoraLXC, Guest, LXCReplacement, Physical, Ubuntu
from inventories.default.providers import FEDORA45


@dataclass(frozen=True)
class Placement:
    name: str
    address: str
    scope: str = field(kw_only=True)
    zone: str = field(default="infra", kw_only=True)
    vmid: int | None = None
    kind: str = "qemu"
    mac: str | None = None
    uuid: str | None = None

    def provider(self, providers):
        source = "smbios" if self.kind == "physical" else "proxmox"
        try:
            return providers[source, self.scope]
        except KeyError:
            raise ValueError(f"{self.name}: unknown provider scope") from None


# Only explicit create can use a placement before the guest is registered.
PLANNED: tuple[Placement, ...] = ()
STAGING: tuple[LXCReplacement, ...] = ()


def vm(*, cores, memory_mib, disk_gib, cpu_model=None, controller=False,
       image=FEDORA45, external_scsi1=None):
    def build(host, provider):
        if host.kind != "qemu" or not host.vmid:
            raise ValueError(f"{host.name}: expected a QEMU VM")
        return Guest(
            name=host.name, address=host.address, vmid=host.vmid, zone=host.zone,
            provider=provider, template=provider.image(image),
            cores=cores, memory_mib=memory_mib, disk_gib=disk_gib, cpu_model=cpu_model,
            controller=controller, external_scsi1=external_scsi1,
        )
    return build


def container(host, provider):
    if host.kind != "lxc" or not host.vmid or not host.mac:
        raise ValueError(f"{host.name}: expected a container with a reviewed MAC")
    return FedoraLXC(name=host.name, address=host.address, zone=host.zone, provider=provider,
                     vmid=host.vmid, mac=host.mac, release=45)


def ubuntu(host, provider):
    if host.kind not in ("lxc", "qemu") or not host.vmid:
        raise ValueError(f"{host.name}: expected a preinstalled guest")
    return Ubuntu(name=host.name, address=host.address, zone=host.zone, provider=provider,
                  vmid=host.vmid, lxc=host.kind == "lxc")


def physical(host, provider):
    if host.kind != "physical" or not host.uuid or not UUID(host.uuid).int:
        raise ValueError(f"{host.name}: expected a physical machine with a registered UUID")
    return Physical(name=host.name, address=host.address, zone=host.zone, provider=provider,
                    uuid=host.uuid, release=45)
