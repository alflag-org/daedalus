"""Resolve effective Ansible settings for the selected inventory members."""

import argparse
import json
from uuid import UUID

from ansible.inventory.manager import InventoryManager
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import init_plugin_loader
from ansible.vars.hostvars import HostVars
from ansible.vars.manager import VariableManager

from inventories.default.assignments import check_variables
from inventories.default.assignments.vector import collector_for
from inventories.default.assignments.zabbix import AGENT_CHILDREN
from inventories.default.hosts import current_inventory, host_entry
from inventories.default.machines import FedoraLXC, Guest, Physical, Ubuntu
from scripts.global_registry import slot_for


def select(name, hostvars, groups, members, service=None):
    matches = [(server, recipe) for server, recipe in members if server.name == name]
    if len(matches) != 1 or name in groups or name not in groups["default"]:
        raise ValueError("expected a managed host")
    server, recipe = matches[0]
    host = hostvars[name]
    if (sum(hostvars[other].get("ansible_host") == server.address for other in groups["all"]) != 1
            or host.get("ansible_host_key_checking") is not True
            or host.get("ansible_connection", "ssh") != "ssh"):
        raise ValueError("ambiguous address or unverified connection")

    # Compare effective Ansible variables after group_vars and host_vars overrides.
    membership, attrs = host_entry(server, recipe)
    expected = {"default", *membership}
    if expected.intersection(AGENT_CHILDREN):
        expected.add("svc_zabbix_agent")
    if set(host["group_names"]) != expected or any(host.get(k) != v for k, v in attrs.items()):
        raise ValueError("inventory differs from the declared allocation")
    if any(key in host and key not in attrs for key in ("physical_uuid", "proxmox_vmid", "lxc_mac")):
        raise ValueError("conflicting machine identity")
    if host["os_distribution"] != ("Ubuntu" if isinstance(server, Ubuntu) else "Fedora"):
        raise ValueError("unexpected operating system")
    check_variables(recipe, host)

    result = {"address": server.address, "platform": server.platform, "components": list(recipe.components_for(service))}
    if {"vector-agent", "vector-aggregator"}.intersection(result["components"]):
        collector_for(server, members)
    if isinstance(server, FedoraLXC):
        result["mac"] = server.mac
        if server.generation:
            result["external_id"] = slot_for(server)
    elif isinstance(server, Guest):
        result["external_id"] = slot_for(server)
    elif isinstance(server, Physical):
        result["machine_id"] = str(UUID(server.uuid))
        result["external_id"] = f"{server.provider.scope}/{result['machine_id']}"
    return result


def targets(names, service=None):
    init_plugin_loader()
    loader = DataLoader()
    inventory = InventoryManager(loader=loader, sources=["inventories/default/hosts.py"])
    variables = VariableManager(loader=loader, inventory=inventory)
    hostvars = HostVars(inventory, variables, loader)
    groups = inventory.get_groups_dict()
    members = current_inventory().members
    return {name: select(name, hostvars, groups, members, service) for name in names}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--service")
    parser.add_argument("hosts", nargs="+")
    args = parser.parse_args()
    print(json.dumps(targets(args.hosts, args.service)))
