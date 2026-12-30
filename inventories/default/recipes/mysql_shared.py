from inventories.default.assignments import (
    ATLAS_HOST,
    AUTOMATIC_UPDATES,
    CLOUDFLARE_SSH_GROUP,
    MYSQL_SHARED_GROUPS,
    OPERATOR,
    OS_BASE,
    QEMU_GUEST_AGENT,
    SSH_SERVER,
    SYSTEMD_RESOLVED,
    VECTOR_AGENT,
    ZABBIX_RESTORED_AGENT,
)
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3"),
    assignments=(
        OS_BASE,
        AUTOMATIC_UPDATES,
        QEMU_GUEST_AGENT,
        OPERATOR,
        ATLAS_HOST,
        SSH_SERVER,
        SYSTEMD_RESOLVED,
        VECTOR_AGENT,

        MYSQL_SHARED_GROUPS,
        CLOUDFLARE_SSH_GROUP,
        ZABBIX_RESTORED_AGENT,
    ),
)

LXC = RECIPE.for_container(cores=2, memory_mib=2048, disk_gib=50)
