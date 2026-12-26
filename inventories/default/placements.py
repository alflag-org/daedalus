"""Combine Registry identities with the construction settings of a host family."""

from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import PurePosixPath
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
    build: dict | None = field(default=None, kw_only=True)

    def provider(self, providers):
        source = "smbios" if self.kind == "physical" else "proxmox"
        try:
            return providers[source, self.scope]
        except KeyError:
            raise ValueError(f"{self.name}: unknown provider scope") from None


STAGING: tuple[LXCReplacement, ...] = ()


def vm(*, cores, memory_mib, disk_gib, cpu_model=None, controller=False,
       image=FEDORA45, root_storage=None, disks=(), boot_disk=None):
    paths = [PurePosixPath(disk.path) for disk in disks]
    if len(set(paths)) != len(paths) or any(parent in paths for path in paths for parent in path.parents):
        raise ValueError("overlapping data mounts")

    def build(host, provider):
        if host.kind != "qemu" or not host.vmid:
            raise ValueError(f"{host.name}: expected a QEMU VM")
        generation = host.build.get("spec", {}).get("image", image) if host.build else image
        return Guest(
            name=host.name, address=host.address, vmid=host.vmid, zone=host.zone,
            provider=provider, template=provider.image(generation),
            cores=cores, memory_mib=memory_mib, disk_gib=disk_gib, cpu_model=cpu_model,
            controller=controller, mac=host.mac, boot_disk=boot_disk, root_storage=root_storage,
            machine_id=host.build["identity"].rsplit("/", 1)[1] if host.build and host.build.get("identity") else None,
            disks=tuple(disk.resolve(host, i) for i, disk in enumerate(disks, 1)),
        )
    return build


@dataclass(frozen=True, kw_only=True)
class Disk:
    storage: str
    size_gib: int
    path: str
    serial: str
    retain: bool = True
    discard: bool = False
    iothread: bool = False
    ssd: bool = False
    volume_id: str | None = None
    uuid: str | None = None
    serial_template: str | None = None

    def resolve(self, host, index):
        from talos import MountPoint

        MountPoint(storage=self.storage, size_gib=self.size_gib, path=self.path, retain=self.retain)
        evidence = disk_record(host, f"scsi{index}")
        serial = self.serial.replace("{host}", host.name)
        # Proxmox SCSI serials are limited to 20 characters. Keep all existing short serials.
        if len(serial) > 20 and "{host}" in self.serial:
            serial = "d-" + sha256(serial.encode()).hexdigest()[:18]
        return replace(self, serial=serial, serial_template=self.serial,
                       volume_id=evidence.get("volume", self.volume_id), uuid=evidence.get("uuid", self.uuid))

    def device(self):
        from talos import DataDisk

        return DataDisk(storage=self.storage, size_gib=self.size_gib, serial=self.serial,
                        retain=self.retain, discard=self.discard, iothread=self.iothread,
                        ssd=self.ssd, volume_id=self.volume_id)


def disk_record(host, slot):
    records = (host.build or {}).get("disks", [])
    return next((disk for disk in records if disk["slot"] == slot), {})


def container(host, provider, *, mounts=(), **settings):
    if host.kind != "lxc" or not host.vmid or not host.mac:
        raise ValueError(f"{host.name}: expected a container with a reviewed MAC")
    if host.build:
        from inventories.default.providers import NEW_CONTAINER
        if "spec" in host.build:
            image, = (item for item in provider.container_images if item.name == host.build["spec"]["image"])
            settings["generation"] = image.generation
        else:
            settings["generation"] = NEW_CONTAINER
    mounts = tuple(replace(m, volume_id=disk_record(host, f"mp{i}").get("volume", m.volume_id))
                   for i, m in enumerate(mounts))
    return FedoraLXC(name=host.name, address=host.address, zone=host.zone, provider=provider,
                     vmid=host.vmid, mac=host.mac, release=45, mounts=mounts, **settings)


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
