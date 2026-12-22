"""Service recipes in inventory order. Staging stays outside production groups."""

from inventories.default.machines import LXCReplacement

from .app import APP
from .connector import CONNECTOR
from .control import CONTROL
from .dns import AUTHORITATIVE, RECURSIVE
from .game import DAEMON, PANEL
from .monitor import MONITOR
from .mysql import SHARED
from .runner import RUNNER
from .workbench import WORKBENCH

SERVICES = (
    WORKBENCH, CONNECTOR, RUNNER, AUTHORITATIVE, RECURSIVE, CONTROL,
    SHARED, APP, PANEL, DAEMON, MONITOR,
)

# Keep Ansible batch order independent of membership. Unlisted services follow in inventory order.
GROUP_ORDER = {
    "platform_lxc": (RUNNER, RECURSIVE, AUTHORITATIVE),
    "cloudflare_ssh_targets": (CONNECTOR, WORKBENCH, RECURSIVE),
    "svc_zabbix_agent": (CONNECTOR, AUTHORITATIVE, RECURSIVE, RUNNER),
}

STAGING: tuple[LXCReplacement, ...] = ()
