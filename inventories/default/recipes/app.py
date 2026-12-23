from inventories.default.assignments import Assignment, FOUNDATION, ZABBIX_RESTORED_AGENT
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=2, memory_mib=1024, disk_gib=30),
    assignments=(
        FOUNDATION,
        Assignment("app", components=("yomiage", "applications")),
        ZABBIX_RESTORED_AGENT,
    ),
)
