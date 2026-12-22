"""Resolve effective Ansible settings for the selected inventory members."""

import json
import sys
from uuid import UUID

from ansible.inventory.manager import InventoryManager
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import init_plugin_loader
from ansible.vars.hostvars import HostVars
from ansible.vars.manager import VariableManager

from inventories.default.hosts import AGENT_CHILDREN, host_entry
from inventories.default.machines import FedoraLXC, Physical, Ubuntu, allocations
from inventories.default.recipes import SERVICES


def select(name, hostvars, groups, services):
    matches = [(server, service) for server, service in allocations(services) if server.name == name]
    if len(matches) != 1 or name in groups or name not in groups["default"]:
        raise ValueError("expected a managed host")
    server, service = matches[0]
    host = hostvars[name]
    if (sum(hostvars[other].get("ansible_host") == server.address for other in groups["all"]) != 1
            or host.get("ansible_host_key_checking") is not True
            or host.get("ansible_connection", "ssh") != "ssh"):
        raise ValueError("ambiguous address or unverified connection")

    # Compare effective Ansible variables after group_vars and host_vars overrides.
    membership, attrs = host_entry(server, service)
    expected = {"default", *membership}
    if expected.intersection(AGENT_CHILDREN):
        expected.add("svc_zabbix_agent")
    if set(host["group_names"]) != expected or any(host.get(k) != v for k, v in attrs.items()):
        raise ValueError("inventory differs from the declared allocation")
    if any(key in host and key not in attrs for key in ("physical_uuid", "proxmox_vmid", "lxc_mac")):
        raise ValueError("conflicting machine identity")
    if host["os_distribution"] != ("Ubuntu" if isinstance(server, Ubuntu) else "Fedora"):
        raise ValueError("unexpected operating system")
    if host.get("services_gameap_daemon_install_only", False) is not service.recipe.install_only:
        raise ValueError("conflicting GameAP installation policy")
    components = list(service.recipe.components)
    if bool(host.get("application_services")) != ("applications" in components):
        raise ValueError("application_services must match the applications component")

    result = {"address": server.address, "platform": server.platform, "components": components}
    if isinstance(server, FedoraLXC):
        result["mac"] = server.mac
    elif isinstance(server, Physical):
        result["machine_id"] = str(UUID(server.uuid))
    return result


def targets(names):
    init_plugin_loader()
    loader = DataLoader()
    inventory = InventoryManager(loader=loader, sources=["inventories/default/hosts.py"])
    variables = VariableManager(loader=loader, inventory=inventory)
    hostvars = HostVars(inventory, variables, loader)
    groups = inventory.get_groups_dict()
    return {name: select(name, hostvars, groups, SERVICES) for name in names}


if __name__ == "__main__":
    print(json.dumps(targets(sys.argv[1:])))
