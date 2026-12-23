from inventories.default.assignments import (
    CLOUDFLARE_SSH_GROUP,
    FOUNDATION,
    MYSQL_SHARED_GROUPS,
    ZABBIX_RESTORED_AGENT,
)
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3"),
    assignments=(
        FOUNDATION,
        MYSQL_SHARED_GROUPS,
        CLOUDFLARE_SSH_GROUP,
        ZABBIX_RESTORED_AGENT,
    ),
)
