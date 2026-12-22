"""Select a recipe by removing the numeric suffix of a registered host name."""

import re

from .app import APP
from .connector import CONNECTOR
from .control import CONTROL
from .dns import AUTHORITATIVE, RECURSIVE
from .game import DAEMON, PANEL
from .monitor import MONITOR
from .mysql import SHARED
from .runner import RUNNER
from .workbench import WORKBENCH

RECIPES = {
    "workbench": WORKBENCH,
    "connector": CONNECTOR,
    "runner": RUNNER,
    "dns-authoritative": AUTHORITATIVE,
    "dns-recursive": RECURSIVE,
    "control": CONTROL,
    "mysql-shared": SHARED,
    "app": APP,
    "game-control": PANEL,
    "game-node": DAEMON,
    "monitor": MONITOR,
}

# Keep Ansible batch order independent of membership. Unlisted recipes follow in inventory order.
GROUP_ORDER = {
    "platform_lxc": (RUNNER, RECURSIVE, AUTHORITATIVE),
    "cloudflare_ssh_targets": (CONNECTOR, WORKBENCH, RECURSIVE),
    "svc_zabbix_agent": (CONNECTOR, AUTHORITATIVE, RECURSIVE, RUNNER),
}


def family(name):
    match = re.fullmatch(r"(.+?)[0-9]+", name)
    return match[1] if match else None


def members(placements):
    by_family = {key: [] for key in RECIPES}
    for host in placements:
        key = family(host.name)
        if key not in by_family:
            raise ValueError("no recipe for the requested host family")
        by_family[key].append(host)

    result = []
    for key, hosts in by_family.items():
        recipe = RECIPES[key]
        for host in sorted(hosts, key=lambda item: item.name):
            server = recipe.machine(host)
            recipe.check_placement(server)
            result.append((server, recipe))
    return result
