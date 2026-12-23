from inventories.default.assignments import FOUNDATION, GAMEAP_PANEL_GROUP, ZABBIX_RESTORED_AGENT
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=2, memory_mib=2048, disk_gib=30),
    assignments=(
        FOUNDATION,
        GAMEAP_PANEL_GROUP,
        ZABBIX_RESTORED_AGENT,
    ),
)
