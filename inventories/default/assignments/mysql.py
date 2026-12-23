"""Placement rules for shared databases, Router clients and MySQL monitoring."""

from .base import Assignment
from .gameap import install_only


MYSQL_ROUTER_GROUP = Assignment(groups=("mysql_router_clients",))
MYSQL_SHARED_GROUPS = Assignment("mysql-shared", groups=("svc_mysql", "svc_zabbix_mysql"))


def check_placement(recipe, server):
    groups = set(recipe.extra_groups)
    if not groups.intersection(MYSQL_SHARED_GROUPS.groups + MYSQL_ROUTER_GROUP.groups):
        return
    if (server.platform != "vm" or server.zone != "infra" or server.cpu_model != "x86-64-v3"
            or server.template.release != 45 or recipe.on_create != "standby"
            or recipe.routes or install_only(recipe)):
        raise ValueError("MySQL requires Fedora 45 infrastructure VMs with x86-64-v3")
    if "svc_mysql" in groups:
        if (recipe.service_components - {"restored-agent", "vector-agent"}
                or groups - {*MYSQL_SHARED_GROUPS.groups, "cloudflare_ssh_targets"}):
            raise ValueError("MySQL requires dedicated database VMs and separate clients")
    elif "svc_zabbix_mysql" in groups:
        raise ValueError("MySQL monitoring requires a database VM")
