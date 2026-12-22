from inventories.default.assignments import YOMIAGE, ZABBIX_AGENT_EXISTING_PSK
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=2, memory_mib=1024, disk_gib=30),
    assignments=(YOMIAGE, ZABBIX_AGENT_EXISTING_PSK),
)
