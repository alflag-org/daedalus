from inventories.default.assignments import GAMEAP_PANEL, ZABBIX_AGENT_EXISTING_PSK
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=2, memory_mib=2048, disk_gib=30),
    assignments=(GAMEAP_PANEL, ZABBIX_AGENT_EXISTING_PSK),
)
