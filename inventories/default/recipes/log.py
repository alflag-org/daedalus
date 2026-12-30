from dataclasses import replace

from talos import MountPoint

from inventories.default.assignments import (
    ATLAS_HOST,
    AUTOMATIC_UPDATES,
    Assignment,
    OPERATOR,
    OS_BASE,
    QEMU_GUEST_AGENT,
    SSH_SERVER,
    VECTOR_AGGREGATOR,
)
from inventories.default.placements import Disk, vm
from inventories.default.recipe import Recipe


LOG_DISK = Disk(storage="hdd-01", size_gib=100, path="/var/log/central", serial="vector-{host}",
                discard=True, iothread=True, retain=True)
LOG_MOUNT = MountPoint(storage=LOG_DISK.storage, size_gib=LOG_DISK.size_gib, path=LOG_DISK.path, retain=True,
                       volume_id="hdd-01:152/vm-152-disk-0.raw")


def collector(host, provider):
    disk = LOG_DISK
    if not host.build:
        # Imported volumes remain tied to their original guest, never to a new allocation.
        if host.name != "log01":
            raise ValueError("unregistered log volume")
        disk = replace(disk, volume_id="hdd-01:147/vm-147-disk-0.raw",
                       uuid="fee0a60b-a55d-42db-99a3-9f3fa2489f08")
    return vm(cores=2, memory_mib=2048, disk_gib=30, root_storage="local-lvm", disks=(disk,))(host, provider)


RECIPE = Recipe(
    machine=collector,
    assignments=(
        OS_BASE,
        AUTOMATIC_UPDATES,
        QEMU_GUEST_AGENT,
        OPERATOR,
        ATLAS_HOST,
        SSH_SERVER,

        VECTOR_AGGREGATOR,
        Assignment("collector-monitoring", ("collector-monitoring",)),
    ),
)

LXC = RECIPE.for_container(cores=2, memory_mib=2048, disk_gib=30, mounts=(LOG_MOUNT,))
