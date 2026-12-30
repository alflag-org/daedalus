"""Zabbix server isolation and existing agent identity."""

from scripts.acceptance import retire_agent

from .base import Assignment


ZABBIX_BUILD_AGENT = Assignment(components=("build-agent",), before_release=retire_agent)
ZABBIX_RESTORED_AGENT = Assignment(components=("restored-agent",))
ZABBIX_MANAGED_AGENT = Assignment(components=("monitoring",))
ZABBIX_SERVER = Assignment("zabbix-server", ("zabbix-server",))
ZABBIX_RECOVERY = Assignment("zabbix-recovery", ("zabbix-recovery",))
AGENT_CHILDREN = ["svc_zabbix_server", "svc_zabbix_mysql", "svc_zabbix_restored"]


def check_assignment(recipe):
    steps = recipe.components
    other_agents = {"monitoring", "restored-agent", "collector-monitoring"}
    if "build-agent" in steps and (recipe.monitoring or other_agents.intersection(steps)):
        raise ValueError("only the build can enroll the new guest agent")
    if "restored-agent" in steps and ("monitoring" in steps or recipe.monitoring or recipe.on_create != "standby"):
        raise ValueError("restore an agent in standby without enrollment")


def check_placement(recipe, server):
    steps = recipe.service_components
    if "monitoring" in steps and not recipe.monitoring:
        raise ValueError("agent enrollment requires a monitoring adapter")
    if "zabbix-server" in steps or "zabbix-recovery" in steps:
        if server.zone != "infra" or len(steps - {"vector-agent"}) != 1 or recipe.extra_groups:
            raise ValueError("Zabbix requires a dedicated infrastructure guest")
        if recipe.routes or recipe.monitoring or recipe.on_create != "standby":
            raise ValueError("restore Zabbix in standby without traffic or enrollment")
