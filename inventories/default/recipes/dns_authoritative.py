from inventories.default.assignments import (
    ATLAS_HOST,
    AUTOMATIC_UPDATES,
    CLOUDFLARE_SSH_GROUP,
    DNS_AUTHORITATIVE,
    OPERATOR,
    OS_BASE,
    SSH_SERVER,
    VECTOR_AGENT,
    ZABBIX_RESTORED_AGENT,
)
from inventories.default.placements import container
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=container,
    assignments=(
        OS_BASE,
        AUTOMATIC_UPDATES,
        OPERATOR,
        ATLAS_HOST,
        SSH_SERVER,
        VECTOR_AGENT,

        DNS_AUTHORITATIVE,
        CLOUDFLARE_SSH_GROUP,
        ZABBIX_RESTORED_AGENT,
    ),
)
