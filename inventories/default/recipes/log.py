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
from inventories.default.placements import vm
from inventories.default.recipe import Recipe


VOLUMES = {"log01": "hdd-01:147/vm-147-disk-0.raw"}


def collector(host, provider):
    return vm(cores=2, memory_mib=2048, disk_gib=30, external_scsi1=VOLUMES.get(host.name))(host, provider)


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
