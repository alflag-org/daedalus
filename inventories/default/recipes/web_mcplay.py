from functools import partial

from talos import MountPoint

from inventories.default.assignments import (
    ATLAS_HOST,
    AUTOMATIC_UPDATES,
    Assignment,
    OPERATOR,
    OS_BASE,
    SSH_SERVER,
    VECTOR_AGENT,
    ZABBIX_RESTORED_AGENT,
)
from inventories.default.placements import container
from inventories.default.recipe import Recipe


WIKI = MountPoint(storage="local-lvm", size_gib=5, path="/srv/dokuwiki", retain=True)

RECIPE = Recipe(
    machine=partial(container, mounts=(WIKI,)),
    assignments=(
        OS_BASE,
        AUTOMATIC_UPDATES,
        OPERATOR,
        ATLAS_HOST,
        SSH_SERVER,
        Assignment("dokuwiki", ("dokuwiki",)),
        # The log reader grants access once Caddy has created its access log.
        VECTOR_AGENT,
        ZABBIX_RESTORED_AGENT,
    ),
)
