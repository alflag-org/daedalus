"""Reusable assignments and checks across all items on a host."""

from . import app, dns, gameap, mysql, runner, vector, zabbix
from .base import Assignment
from .dns import DNS_AUTHORITATIVE, DNS_RECURSIVE
from .gameap import GAMEAP_DAEMON, GAMEAP_DAEMON_INSTALL_ONLY, GAMEAP_PANEL
from .mysql import MYSQL_ROUTER_GROUP, MYSQL_SHARED_GROUPS
from .runner import GITHUB_RUNNER
from .vector import VECTOR_AGENT, VECTOR_AGGREGATOR
from .zabbix import ZABBIX_BUILD_AGENT, ZABBIX_MANAGED_AGENT, ZABBIX_RESTORED_AGENT, ZABBIX_RECOVERY, ZABBIX_SERVER


OS_BASE = Assignment(components=("os-base",))
AUTOMATIC_UPDATES = Assignment(components=("automatic-updates",))
VM_SWAP = Assignment(components=("vm-swap",))
QEMU_GUEST_AGENT = Assignment(components=("qemu-guest-agent",))
OPERATOR = Assignment(components=("operator",))
ATLAS_HOST = Assignment(components=("atlas-host",))
SSH_SERVER = Assignment(components=("ssh-server",))
SYSTEMD_RESOLVED = Assignment(components=("systemd-resolved",))

CONNECTOR = Assignment("connector", ("connector",))
VALKEY = Assignment("valkey", ("valkey",))
CLOUDFLARE_SSH_GROUP = Assignment(groups=("cloudflare_ssh_targets",))
WORKBENCH_GROUP = Assignment("workbench", groups=("svc_workbench",))

# Only explicit playbook groups may be assigned independently of their components.
EXTRA_GROUPS = {
    group for item in (CLOUDFLARE_SSH_GROUP, MYSQL_ROUTER_GROUP, MYSQL_SHARED_GROUPS, WORKBENCH_GROUP)
    for group in item.groups
}


def check_assignment(recipe):
    vector.check_assignment(recipe)
    dns.check_assignment(recipe)
    runner.check_assignment(recipe)
    zabbix.check_assignment(recipe)
    gameap.check_assignment(recipe)


def check_placement(recipe, server):
    vector.check_placement(recipe, server)
    gameap.check_placement(recipe, server)
    if server.platform != "ubuntu":
        zabbix.check_placement(recipe, server)
        mysql.check_placement(recipe, server)


def check_variables(recipe, host):
    app.check_variables(recipe, host)
    gameap.check_variables(recipe, host)
