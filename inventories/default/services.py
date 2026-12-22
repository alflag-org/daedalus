"""Reusable service definitions. Recipes assign services to host families."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Service:
    name: str
    components: tuple[str, ...]


@dataclass(frozen=True)
class Operation:
    """Target groups for explicit playbooks. A named preparation runs only the shared steps."""

    groups: tuple[str, ...]
    prepare_as: str | None = None


YOMIAGE = Service("app", ("yomiage", "applications"))
CONNECTOR = Service("connector", ("connector",))
DNS_AUTHORITATIVE = Service("dns-authoritative", ("dns-authoritative",))
DNS_RECURSIVE = Service("dns-recursive", ("dns-recursive",))
GAMEAP_DAEMON = Service("gameap-daemon", ("gameap-daemon",))
GITHUB_RUNNER = Service("github-runner", ("github-runner",))
ZABBIX_SERVER = Service("zabbix-server", ("zabbix-server",))
ZABBIX_RECOVERY = Service("zabbix-recovery", ("zabbix-recovery",))

CLOUDFLARE_SSH = Operation(("cloudflare_ssh_targets",))
GAMEAP_PANEL = Operation(("svc_gameap_panel",), prepare_as="gameap-panel")
MYSQL_ROUTER = Operation(("mysql_router_clients",))
MYSQL_SHARED = Operation(("svc_mysql", "svc_zabbix_mysql"), prepare_as="mysql-shared")
WORKBENCH = Operation(("svc_workbench",), prepare_as="workbench")
