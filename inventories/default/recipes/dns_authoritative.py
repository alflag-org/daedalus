from inventories.default.assignments import (
    CLOUDFLARE_SSH_GROUP,
    DNS_AUTHORITATIVE,
    FOUNDATION,
    ZABBIX_RESTORED_AGENT,
)
from inventories.default.placements import container
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=container,
    assignments=(
        FOUNDATION,
        DNS_AUTHORITATIVE,
        CLOUDFLARE_SSH_GROUP,
        ZABBIX_RESTORED_AGENT,
    ),
)
