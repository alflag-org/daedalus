"""Reusable assignments and checks across all items on a host."""

from . import app, dns, gameap, mysql, runner, zabbix
from .app import YOMIAGE
from .base import Assignment
from .dns import DNS_AUTHORITATIVE, DNS_RECURSIVE
from .gameap import GAMEAP_DAEMON, GAMEAP_PANEL
from .mysql import MYSQL_ROUTER, MYSQL_SHARED
from .runner import GITHUB_RUNNER
from .zabbix import ZABBIX_AGENT_EXISTING_PSK, ZABBIX_AGENT_MANAGED_PSK, ZABBIX_RECOVERY, ZABBIX_SERVER


CONNECTOR = Assignment("connector", ("connector",))
CLOUDFLARE_SSH = Assignment(groups=("cloudflare_ssh_targets",))
WORKBENCH = Assignment("workbench", groups=("svc_workbench",))

# Only explicit playbook groups may be assigned independently of their components.
EXTRA_GROUPS = {
    group for item in (CLOUDFLARE_SSH, GAMEAP_PANEL, MYSQL_ROUTER, MYSQL_SHARED, WORKBENCH)
    for group in item.groups
}


def check_assignment(recipe):
    dns.check_assignment(recipe)
    runner.check_assignment(recipe)
    zabbix.check_assignment(recipe)
    gameap.check_assignment(recipe)


def check_placement(recipe, server):
    gameap.check_placement(recipe, server)
    if server.platform != "ubuntu":
        zabbix.check_placement(recipe, server)
        mysql.check_placement(recipe, server)


def check_variables(recipe, host):
    app.check_variables(recipe, host)
    gameap.check_variables(recipe, host)
