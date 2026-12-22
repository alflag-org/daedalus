"""Reusable services and checks on the whole host, including co-located services."""

from . import app, dns, gameap, mysql, runner, zabbix
from .app import YOMIAGE
from .base import Service
from .dns import DNS_AUTHORITATIVE, DNS_RECURSIVE
from .gameap import GAMEAP_DAEMON, GAMEAP_PANEL
from .mysql import MYSQL_ROUTER, MYSQL_SHARED
from .runner import GITHUB_RUNNER
from .zabbix import ZABBIX_SERVER, ZABBIX_RECOVERY


CONNECTOR = Service("connector", ("connector",))
CLOUDFLARE_SSH = Service(groups=("cloudflare_ssh_targets",))
WORKBENCH = Service("workbench", groups=("svc_workbench",))

# Only explicit playbook groups may be assigned independently of their components.
EXTRA_GROUPS = {
    group for service in (CLOUDFLARE_SSH, GAMEAP_PANEL, MYSQL_ROUTER, MYSQL_SHARED, WORKBENCH)
    for group in service.groups
}


def check_assignment(recipe):
    dns.check_assignment(recipe)
    gameap.check_assignment(recipe)
    runner.check_assignment(recipe)
    zabbix.check_assignment(recipe)


def check_placement(recipe, server):
    gameap.check_placement(recipe, server)
    if server.platform != "ubuntu":
        zabbix.check_placement(recipe, server)
        mysql.check_placement(recipe, server)


def check_variables(recipe, host):
    app.check_variables(recipe, host)
    gameap.check_variables(recipe, host)
