from inventories.default.assignments import (
    CLOUDFLARE_SSH_GROUP,
    FOUNDATION,
    MYSQL_ROUTER_GROUP,
    WORKBENCH_GROUP,
    ZABBIX_MANAGED_AGENT,
)
from inventories.default.placements import ubuntu
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=ubuntu,
    assignments=(
        FOUNDATION,
        MYSQL_ROUTER_GROUP,
        WORKBENCH_GROUP,
        CLOUDFLARE_SSH_GROUP,
        ZABBIX_MANAGED_AGENT,
    ),
)
