from inventories.default.assignments import GAMEAP_DAEMON, ZABBIX_AGENT_EXISTING_PSK
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=4, memory_mib=8192, disk_gib=20),
    assignments=(GAMEAP_DAEMON, ZABBIX_AGENT_EXISTING_PSK),
)
