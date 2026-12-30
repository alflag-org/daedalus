#!/usr/bin/env python3
"""Export the site's Python definitions through the Ansible inventory script protocol."""

import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from inventories.default.assignments.vector import receiver_port
from inventories.default.assignments.zabbix import AGENT_CHILDREN
from inventories.default.components import COMPONENTS
from inventories.default.machines import ATLAS, FedoraLXC, Guest, Ubuntu, addresses
from inventories.default.network import RESOLVERS
from inventories.default.recipes import GROUP_ORDER, legacy_family
from scripts.global_registry import Snapshot, read_inventory

SNAPSHOT = "DAEDALUS_INVENTORY"


def describe(server, recipe):
    """Expose what provision runs and what only selects explicit playbooks."""
    plan = {
        "platform": server.platform,
        "zone": server.zone,
        "apply": [
            {
                "component": step,
                "playbook": f"playbooks/{COMPONENTS[step].path}",
                "role": COMPONENTS[step].role,
                "group": COMPONENTS[step].group_for(server.platform),
                "service": item.name,
            }
            for item in recipe.assignments for step in item.components
        ],
        "groups_only": [
            {"service": item.name, "groups": list(item.groups)}
            for item in recipe.assignments if item.groups
        ],
    }
    if isinstance(server, Guest):
        plan["vm"] = {
            "image": server.template.name, "cores": server.cores, "cpu_model": server.cpu_model,
            "memory_mib": server.memory_mib, "disk_gib": server.disk_gib, "root_storage": server.storage,
            "disks": [dict(path=d.path, storage=d.storage, size_gib=d.size_gib, retain=d.retain) for d in server.disks],
        }
        if server.controller:
            plan["apply"] = []
            plan["controller_setup"] = "playbooks/operations/deploy-controller.yml"
    return plan


def host_entry(server, recipe):
    attrs = {
        "ansible_host": server.address,
        "provider_alias": server.provider.alias,
        "registry_location": server.provider.location,
        "network_zone": server.zone,
        "network_zones": server.provider.zones,
        "recipe_family": server.build_family or legacy_family(server.name),
        "recipe_components": list(recipe.components),
        "recipe_host_roles": recipe.host_roles,
    }
    if server.build_id:
        import shlex
        from scripts.bootstrap import ssh_options
        attrs["ansible_ssh_args"] = shlex.join(["-o", "ForwardAgent=no", "-o", "IdentitiesOnly=yes",
                                                "-o", "IdentityAgent=none", *ssh_options(server.build_id)])
    if server.provider.resolvers != RESOLVERS:
        attrs["network_dns_resolver_hosts"] = list(server.provider.resolvers)
    if "vector-agent" in recipe.components:
        attrs["vector_receiver_port"] = receiver_port(server)
    if "gameap-daemon" in recipe.components:
        if isinstance(server, FedoraLXC):
            mount, = server.mounts
            attrs["services_gameap_daemon_volume"] = mount.volume_id
        elif isinstance(server, Guest):
            for disk in server.disks:
                if disk.path == "/srv/gameap" and disk.uuid:
                    attrs["services_gameap_daemon_data_uuid"] = disk.uuid
    if "vector-aggregator" in recipe.components:
        devices = server.mounts if isinstance(server, FedoraLXC) else server.disks
        disk, = (item for item in devices if item.path == "/var/log/central")
        attrs["vector_volume"] = disk.volume_id
        if isinstance(server, Guest):
            attrs["vector_disk_serial"] = disk.serial
            if disk.uuid:
                attrs["vector_filesystem_uuid"] = disk.uuid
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
            attrs["vector_proxmox_url"] = server.provider.url
            attrs["vector_proxmox_tls_name"] = server.provider.tls_server_name
    else:
        groups.append("platform_physical")
        attrs.update(fedora_release=str(server.release), physical_uuid=server.uuid)
    return groups, attrs


def current_inventory():
    # Pass the same normalized data to target checks and each playbook in a run.
    if SNAPSHOT in os.environ:
        return Snapshot.load(os.environ[SNAPSHOT])
    return read_inventory()


def inventory(members, devices, aliases):
    addresses((server for server, _ in members), devices)
    groups = {name: [] for name in (
        "mgmt", "infra", "dmz", "web_hosts", "os_ubuntu", "control_plane_nodes",
        "svc_zabbix_agent", *AGENT_CHILDREN,
    )}
    variables = {name: {"ansible_host": ip} for name, ip in devices.items()}
    for server, recipe in members:
        membership, variables[server.name] = host_entry(server, recipe)
        for group in membership:
            groups.setdefault(group, []).append(server.name)

    # Keep explicit play patterns valid when a service has no remaining members.
    for group in ("svc_dns_recursive", "svc_dns_authoritative", "svc_dokuwiki", "svc_vector_agent"):
        groups.setdefault(group, [])

    for group, order in GROUP_ORDER.items():
        priority = {key: index for index, key in enumerate(order)}
        groups.get(group, []).sort(key=lambda name: priority.get(variables[name]["recipe_family"], len(order)))

    result = {group: {"hosts": members} for group, members in groups.items()}
    result["svc_zabbix_agent"]["children"] = AGENT_CHILDREN
    result.update({
        "_meta": {"hostvars": variables},
        "all": {"children": ["default", "zabbix_remote_targets"]},
        "default": {"children": list(groups), "vars": {
            "atlas_cli_bin": ATLAS, "registry_dns": aliases, "network_dns_resolver_hosts": list(RESOLVERS),
        }},
        "zabbix_remote_targets": {"children": ["zabbix_network_devices"]},
        "zabbix_network_devices": {"hosts": list(devices)},
    })
    return result


if __name__ == "__main__":
    snapshot = current_inventory()
    selected = snapshot.members
    data = inventory(selected, snapshot.devices, snapshot.aliases)
    if sys.argv[1:] == ["--list"]:
        print(json.dumps(data))
    elif len(sys.argv) == 3 and sys.argv[1] == "--host":
        name = sys.argv[2]
        attrs = data["_meta"]["hostvars"].get(name, {})
        for server, recipe in selected:
            if server.name == name:
                attrs = {"recipe": describe(server, recipe), **attrs}
                break
        print(json.dumps(attrs, indent=2))
    else:
        raise SystemExit("expected --list or --host NAME")
