"""Zabbix server isolation and existing agent identity."""

from .base import Assignment


ZABBIX_AGENT_EXISTING_PSK = Assignment(components=("restored-agent",))
ZABBIX_AGENT_MANAGED_PSK = Assignment(components=("monitoring",))
ZABBIX_SERVER = Assignment("zabbix-server", ("zabbix-server",))
ZABBIX_RECOVERY = Assignment("zabbix-recovery", ("zabbix-recovery",))
AGENT_CHILDREN = ["svc_zabbix_server", "svc_zabbix_mysql", "svc_zabbix_restored"]


def check_assignment(recipe):
    steps = recipe.components
    if "restored-agent" in steps and ("monitoring" in steps or recipe.monitoring or recipe.on_create != "standby"):
        raise ValueError("restore an agent in standby without enrollment")


def check_placement(recipe, server):
    steps = recipe.components
    if "monitoring" in steps and not recipe.monitoring:
        raise ValueError("agent enrollment requires a monitoring adapter")
    if "zabbix-server" in steps or "zabbix-recovery" in steps:
        if server.zone != "infra" or len(steps) != 2 or recipe.extra_groups:
            raise ValueError("Zabbix requires a dedicated infrastructure VM")
        if recipe.routes or recipe.monitoring or recipe.on_create != "standby":
            raise ValueError("restore Zabbix in standby without traffic or enrollment")
