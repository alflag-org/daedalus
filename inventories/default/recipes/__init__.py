"""Host recipes are grouped by hostname prefix. Staging hosts stay outside production groups."""

from inventories.default.machines import LXCReplacement

from . import app, connector, control, dns, game, monitor, mysql, runner, workbench

SERVERS = (
    *workbench.SERVERS,
    *connector.SERVERS,
    *runner.SERVERS,
    *dns.AUTHORITATIVE,
    *dns.RECURSIVE,
    *control.SERVERS,
    *mysql.SERVERS,
    *app.SERVERS,
    *game.SERVERS,
    *monitor.SERVERS,
)

# Keep Ansible batch order independent of membership. Unlisted hosts follow in inventory order.
GROUP_ORDER = {
    "platform_lxc": (*runner.SERVERS, *dns.RECURSIVE, *dns.AUTHORITATIVE),
    "cloudflare_ssh_targets": (*connector.SERVERS, *workbench.SERVERS, *dns.RECURSIVE),
    "svc_zabbix_agent": (*connector.SERVERS, *dns.AUTHORITATIVE, *dns.RECURSIVE, *runner.SERVERS),
}

STAGING: tuple[LXCReplacement, ...] = ()
