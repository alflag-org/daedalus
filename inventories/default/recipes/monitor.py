from inventories.default.assignments import FOUNDATION, ZABBIX_SERVER
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=4, memory_mib=4096, disk_gib=50),
    assignments=(
        FOUNDATION,
        ZABBIX_SERVER,
    ),
)
