#!/usr/bin/env python3
"""Export the site's Python definitions through the Ansible inventory script protocol."""

import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from inventories.default.assignments.zabbix import AGENT_CHILDREN
from inventories.default.components import COMPONENTS
from inventories.default.machines import ATLAS, FedoraLXC, Guest, Ubuntu, addresses
from inventories.default.network import DEVICES, RESOLVERS, ZONES
from inventories.default.placements import Placement
from inventories.default.recipes import GROUP_ORDER, family, members
from scripts.global_registry import read_placements

SNAPSHOT = "DAEDALUS_INVENTORY"


def describe(server, recipe):
    """Expose what provision runs and what only selects explicit playbooks."""
    controller = isinstance(server, Guest) and server.controller
    plan = {
        "apply": [
            {"component": step, "playbook": f"playbooks/{COMPONENTS[step].path}", "service": item.name}
            for item in recipe.assignments if not controller for step in item.components
        ],
        "groups_only": [
            {"service": item.name, "groups": list(item.groups)}
            for item in recipe.assignments if item.groups
        ],
    }
    if controller:
        plan["controller_setup"] = "playbooks/operations/deploy-controller.yml"
    return plan


def host_entry(server, recipe):
    attrs = {
        **dict.fromkeys(recipe.host_flags, True),
        "ansible_host": server.address,
        "provider_alias": server.provider.alias,
        "recipe_family": family(server.name),
        "recipe_components": list(recipe.components),
    }
    if server.provider.zones != ZONES:
        attrs["network_zones"] = server.provider.zones
    if server.provider.resolvers != RESOLVERS:
        attrs["network_dns_resolver_hosts"] = list(server.provider.resolvers)
    groups = [server.zone, *recipe.groups(server)]
    if isinstance(server, Ubuntu):
        groups.extend(("os_ubuntu", "provider_proxmox", "platform_lxc" if server.lxc else "platform_vm"))
    elif isinstance(server, FedoraLXC):
        groups.extend(("provider_proxmox", "platform_lxc"))
        attrs.update(fedora_release=str(server.release), proxmox_vmid=server.vmid, lxc_mac=server.mac)
    elif isinstance(server, Guest):
        groups.extend(("provider_proxmox", "platform_vm"))
        attrs.update(fedora_release=str(server.template.release), proxmox_vmid=server.vmid)
        if server.controller:
            groups.append("control_plane_nodes")
    else:
        groups.append("platform_physical")
        attrs.update(fedora_release=str(server.release), physical_uuid=server.uuid)
    return groups, attrs


def current_members():
    # The controller passes only normalized placements, never credentials or raw Registry rows.
    if SNAPSHOT in os.environ:
        return members(Placement(**item) for item in json.loads(os.environ[SNAPSHOT]))
    return members(read_placements())


def inventory(members):
    addresses(server for server, _ in members)
    groups = {name: [] for name in (
        "mgmt", "infra", "dmz", "web_hosts", "os_ubuntu", "control_plane_nodes",
        "svc_zabbix_agent", *AGENT_CHILDREN,
    )}
    variables = dict(DEVICES)
    for server, recipe in members:
        membership, variables[server.name] = host_entry(server, recipe)
        for group in membership:
            groups.setdefault(group, []).append(server.name)

    for group, order in GROUP_ORDER.items():
        priority = {key: index for index, key in enumerate(order)}
        groups.get(group, []).sort(key=lambda name: priority.get(family(name), len(order)))

    result = {group: {"hosts": members} for group, members in groups.items()}
    result["svc_zabbix_agent"]["children"] = AGENT_CHILDREN
    result.update({
        "_meta": {"hostvars": variables},
        "all": {"children": ["default", "zabbix_remote_targets"]},
        "default": {"children": list(groups), "vars": {
            "atlas_cli_bin": ATLAS, "network_zones": ZONES, "network_dns_resolver_hosts": list(RESOLVERS),
        }},
        "zabbix_remote_targets": {"children": ["zabbix_network_devices"]},
        "zabbix_network_devices": {"hosts": list(DEVICES)},
    })
    return result


if __name__ == "__main__":
    selected = current_members()
    data = inventory(selected)
    if sys.argv[1:] == ["--list"]:
        print(json.dumps(data))
    elif len(sys.argv) == 3 and sys.argv[1] == "--host":
        name = sys.argv[2]
        attrs = data["_meta"]["hostvars"].get(name, {})
        for server, recipe in selected:
            if server.name == name:
                attrs["recipe"] = describe(server, recipe)
                break
        print(json.dumps(attrs, indent=2))
    else:
        raise SystemExit("expected --list or --host NAME")
