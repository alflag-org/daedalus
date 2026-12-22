#!/usr/bin/env python3
"""Export the site's Python definitions through the Ansible inventory script protocol."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from inventories.default.machines import ATLAS, Guest, SERVERS, addresses
from inventories.default.network import DEVICES, FEDORA_LXC, GROUPS, RESOLVERS, UBUNTU, ZONES


def inventory(servers):
    addresses(servers)
    groups = {"mgmt": [], "infra": [], "dmz": [], "provider_proxmox": list(UBUNTU), "os_ubuntu": list(UBUNTU)}
    variables = dict(DEVICES)
    for name, (address, zone) in UBUNTU.items():
        groups[zone].append(name)
        variables[name] = {"ansible_host": address}
    for name, ct in FEDORA_LXC.items():
        groups[ct.zone].append(name)
        groups["provider_proxmox"].append(name)
        variables[name] = {"ansible_host": ct.address, "fedora_release": str(ct.release),
                           "proxmox_vmid": ct.vmid, "lxc_mac": ct.mac}
    for group, members in GROUPS.items():
        if not set(members) <= (UBUNTU.keys() | FEDORA_LXC.keys()):
            raise ValueError("unknown existing member")
        groups[group] = list(members)

    for server in servers:
        attrs = {"ansible_host": server.address}
        if isinstance(server, Guest):
            attrs.update(fedora_release=str(server.template.release), proxmox_vmid=server.vmid)
            placement = ("provider_proxmox", "platform_vm")
            if server.controller:
                placement += ("control_plane_nodes",)
        else:
            attrs.update(fedora_release=str(server.release), physical_uuid=server.uuid)
            placement = ("platform_physical",)
        if server.recipe.install_only:
            attrs["services_gameap_daemon_install_only"] = True
        variables[server.name] = attrs
        for group in (server.zone, *placement, *server.groups):
            groups.setdefault(group, []).append(server.name)

    result = {group: {"hosts": members} for group, members in groups.items()}
    result["svc_zabbix_agent"]["children"] = ["svc_zabbix_server", "svc_zabbix_mysql", "svc_zabbix_restored"]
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
    data = inventory(SERVERS)
    if sys.argv[1:] == ["--list"]:
        print(json.dumps(data))
    elif len(sys.argv) == 3 and sys.argv[1] == "--host":
        print(json.dumps(data["_meta"]["hostvars"].get(sys.argv[2], {})))
    else:
        raise SystemExit("expected --list or --host NAME")
