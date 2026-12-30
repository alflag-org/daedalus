from inventories.default.assignments import (
    ATLAS_HOST,
    AUTOMATIC_UPDATES,
    OPERATOR,
    OS_BASE,
    QEMU_GUEST_AGENT,
    SSH_SERVER,
    VECTOR_AGENT,
    ZABBIX_SERVER,
)
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=4, memory_mib=4096, disk_gib=50),
    assignments=(
        OS_BASE,
        AUTOMATIC_UPDATES,
        QEMU_GUEST_AGENT,
        OPERATOR,
        ATLAS_HOST,
        SSH_SERVER,
        VECTOR_AGENT,

        ZABBIX_SERVER,
    ),
)

LXC = RECIPE.for_container(cores=4, memory_mib=4096, disk_gib=50)
