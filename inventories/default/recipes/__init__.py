"""Service families share one inventory. Staging hosts stay outside production groups."""

from inventories.default.machines import LXCReplacement

from . import applications, connectors, control, dns, gameap, mysql, runner, zabbix

SERVERS = (
    control.WORKBENCH,
    *connectors.SERVERS,
    *runner.SERVERS,
    *dns.AUTHORITATIVE,
    *dns.RECURSIVE,
    control.CONTROLLER,
    *mysql.SERVERS,
    *applications.SERVERS,
    *gameap.SERVERS,
    *zabbix.SERVERS,
)

# Keep Ansible batch order independent of membership. Unlisted hosts follow in inventory order.
GROUP_ORDER = {
    "platform_lxc": (*runner.SERVERS, *dns.RECURSIVE, *dns.AUTHORITATIVE),
    "cloudflare_ssh_targets": (*connectors.SERVERS, control.WORKBENCH, *dns.RECURSIVE),
    "svc_zabbix_agent": (*connectors.SERVERS, *dns.AUTHORITATIVE, *dns.RECURSIVE, *runner.SERVERS),
}

STAGING: tuple[LXCReplacement, ...] = ()
