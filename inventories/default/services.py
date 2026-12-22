"""Reusable service definitions. Recipes assign services to host families."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Service:
    """A CLI name selects the service. Only components participate in apply."""

    name: str | None = None
    components: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()


YOMIAGE = Service("app", ("yomiage", "applications"))
CONNECTOR = Service("connector", ("connector",))
DNS_AUTHORITATIVE = Service("dns-authoritative", ("dns-authoritative",))
DNS_RECURSIVE = Service("dns-recursive", ("dns-recursive",))
GAMEAP_DAEMON = Service("gameap-daemon", ("gameap-daemon",))
GITHUB_RUNNER = Service("github-runner", ("github-runner",))
ZABBIX_SERVER = Service("zabbix-server", ("zabbix-server",))
ZABBIX_RECOVERY = Service("zabbix-recovery", ("zabbix-recovery",))

CLOUDFLARE_SSH = Service(groups=("cloudflare_ssh_targets",))
GAMEAP_PANEL = Service("gameap-panel", groups=("svc_gameap_panel",))
MYSQL_ROUTER = Service(groups=("mysql_router_clients",))
MYSQL_SHARED = Service("mysql-shared", groups=("svc_mysql", "svc_zabbix_mysql"))
WORKBENCH = Service("workbench", groups=("svc_workbench",))
