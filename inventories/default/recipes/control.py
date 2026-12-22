from inventories.default.assignments import CLOUDFLARE_SSH, MYSQL_ROUTER, ZABBIX_AGENT_EXISTING_PSK
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3", controller=True),
    assignments=(MYSQL_ROUTER, CLOUDFLARE_SSH, ZABBIX_AGENT_EXISTING_PSK),
)
