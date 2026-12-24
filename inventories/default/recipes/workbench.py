from inventories.default.assignments import (
    ATLAS_HOST,
    AUTOMATIC_UPDATES,
    CLOUDFLARE_SSH_GROUP,
    MYSQL_ROUTER_GROUP,
    OPERATOR,
    OS_BASE,
    QEMU_GUEST_AGENT,
    SSH_SERVER,
    SYSTEMD_RESOLVED,
    VECTOR_AGENT,
    VM_SWAP,
    WORKBENCH_GROUP,
    ZABBIX_MANAGED_AGENT,
)
from inventories.default.placements import ubuntu
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=ubuntu,
    assignments=(
        OS_BASE,
        AUTOMATIC_UPDATES,
        VM_SWAP,
        QEMU_GUEST_AGENT,
        OPERATOR,
        ATLAS_HOST,
        SSH_SERVER,
        SYSTEMD_RESOLVED,
        VECTOR_AGENT,

        MYSQL_ROUTER_GROUP,
        WORKBENCH_GROUP,
        CLOUDFLARE_SSH_GROUP,
        ZABBIX_MANAGED_AGENT,
    ),
)
