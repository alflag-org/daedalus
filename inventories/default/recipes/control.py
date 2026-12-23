from inventories.default.assignments import (
    CLOUDFLARE_SSH_GROUP,
    FOUNDATION,
    MYSQL_ROUTER_GROUP,
    ZABBIX_RESTORED_AGENT,
)
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

# Controller assignments supply inventory groups only. Use deploy-controller.yml for setup.
RECIPE = Recipe(
    machine=vm(cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3", controller=True),
    assignments=(
        FOUNDATION,
        MYSQL_ROUTER_GROUP,
        CLOUDFLARE_SSH_GROUP,
        ZABBIX_RESTORED_AGENT,
    ),
)
