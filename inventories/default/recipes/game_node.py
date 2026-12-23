from inventories.default.assignments import FOUNDATION, GAMEAP_DAEMON_INSTALL_ONLY, ZABBIX_RESTORED_AGENT
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=4, memory_mib=8192, disk_gib=20),
    assignments=(
        FOUNDATION,
        GAMEAP_DAEMON_INSTALL_ONLY,
        ZABBIX_RESTORED_AGENT,
    ),
)
