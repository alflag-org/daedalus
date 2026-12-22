from inventories.default.assignments import CLOUDFLARE_SSH, DNS_RECURSIVE, ZABBIX_AGENT_EXISTING_PSK
from inventories.default.placements import container
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=container,
    assignments=(DNS_RECURSIVE, CLOUDFLARE_SSH, ZABBIX_AGENT_EXISTING_PSK),
)
