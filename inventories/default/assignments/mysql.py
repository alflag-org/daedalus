"""Placement rules for shared databases, Router clients and MySQL monitoring."""

from .base import Assignment


MYSQL_ROUTER_GROUP = Assignment(groups=("mysql_router_clients",))
MYSQL_SHARED_GROUPS = Assignment("mysql-shared", groups=("svc_mysql", "svc_zabbix_mysql"))


def check_placement(recipe, server):
    groups = set(recipe.extra_groups)
    if not groups.intersection(MYSQL_SHARED_GROUPS.groups + MYSQL_ROUTER_GROUP.groups):
        return
    # Containers inherit CPU features. The mysql_tools role verifies them inside the guest.
    game_router = "mysql_router_clients" in groups and {"gameap-panel", "gameap-daemon"} & recipe.service_components
    lxc = server.platform == "lxc" and server.release == 45 and ("svc_mysql" in groups or game_router)
    vm = server.platform == "vm" and server.template.release == 45 and server.cpu_model == "x86-64-v3"
    if not (lxc or vm) or server.zone != "infra" or recipe.on_create != "standby" or recipe.routes:
        raise ValueError("MySQL requires Fedora 45 infrastructure guests with x86-64-v3")
    if "svc_mysql" in groups:
        if (recipe.service_components - {"restored-agent", "vector-agent"}
                or groups - {*MYSQL_SHARED_GROUPS.groups, "cloudflare_ssh_targets"}):
            raise ValueError("MySQL requires dedicated database guests and separate clients")
    elif "svc_zabbix_mysql" in groups:
        raise ValueError("MySQL monitoring requires a database guest")


def topology_operation(members, action, target=None, *, fenced=None, confirmation=None):
    """Bind a decision to one Registry snapshot before resolving any secrets."""
    databases = [s.name for s, recipe in members if "svc_mysql" in recipe.extra_groups]
    if len(databases) != 2 or len(set(databases)) != 2:
        raise ValueError("expected two distinct ReplicaSet members")
    if action != "failover" and (fenced is not None or confirmation is not None):
        raise ValueError("only emergency failover accepts isolation or confirmation")
    if action == "status":
        if target is not None and target not in databases:
            raise ValueError("unknown primary")
        observer = target if target is not None else databases[0]
        inputs = {"mysql_replicaset_status_host": observer}
        if target is not None:
            inputs["mysql_expected_primary"] = target
        return [observer], inputs

    if target not in databases or action not in {"switchover", "failover"}:
        raise ValueError("expected a named ReplicaSet member and operation")
    if not any("mysql_router_clients" in recipe.extra_groups for _, recipe in members):
        raise ValueError("no Router clients to verify")
    for component in ("dns-authoritative", "dns-recursive"):
        if len({s.name for s, recipe in members if component in recipe.components}) != 2:
            raise ValueError("expected two DNS servers per role")

    inputs = {"mysql_target_primary": target}
    if action == "switchover":
        return databases, inputs
    if confirmation != f"force:{target}" or fenced not in databases or fenced == target:
        raise ValueError("expected confirmation for this target and isolation of the other member")
    inputs.update(mysql_failover_fenced_primary=fenced, mysql_failover_confirmation=confirmation)
    return [target], inputs
