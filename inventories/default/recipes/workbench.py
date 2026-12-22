from inventories.default.assignments import CLOUDFLARE_SSH, MYSQL_ROUTER, WORKBENCH, ZABBIX_AGENT_MANAGED_PSK
from inventories.default.placements import ubuntu
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=ubuntu,
    assignments=(MYSQL_ROUTER, WORKBENCH, CLOUDFLARE_SSH, ZABBIX_AGENT_MANAGED_PSK),
)
