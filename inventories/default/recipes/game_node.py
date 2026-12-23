from inventories.default.assignments import (
    ATLAS_HOST,
    AUTOMATIC_UPDATES,
    GAMEAP_DAEMON_INSTALL_ONLY,
    OPERATOR,
    OS_BASE,
    QEMU_GUEST_AGENT,
    SSH_SERVER,
    VECTOR_AGENT,
    ZABBIX_RESTORED_AGENT,
)
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=4, memory_mib=8192, disk_gib=20),
    assignments=(
        OS_BASE,
        AUTOMATIC_UPDATES,
        QEMU_GUEST_AGENT,
        OPERATOR,
        ATLAS_HOST,
        SSH_SERVER,
        VECTOR_AGENT,

        GAMEAP_DAEMON_INSTALL_ONLY,
        ZABBIX_RESTORED_AGENT,
    ),
)
