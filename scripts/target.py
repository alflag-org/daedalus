"""Resolve effective Ansible settings for a single verified inventory target."""

import json
import sys
from uuid import UUID

from ansible.inventory.manager import InventoryManager
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import init_plugin_loader
from ansible.vars.hostvars import HostVars
from ansible.vars.manager import VariableManager

from inventories.default.machines import Guest, SERVERS
from inventories.default.network import FEDORA_LXC, UBUNTU


def service_components(host, membership):
    if "svc_zabbix_recovery" in membership:
        if host.get("application_services") or "platform_vm" not in membership or "os_ubuntu" in membership:
            raise ValueError("Zabbix recovery requires a dedicated Fedora VM")
        return ["zabbix-recovery"]
    if "svc_zabbix_server" in membership and "os_ubuntu" not in membership:
        return ["zabbix-server"]
    components = []
    if "svc_dns_recursive" in membership:
        components.append("dns-recursive")
    if "svc_dns_authoritative" in membership:
        components.append("dns-authoritative")
    if len(components) > 1:
        raise ValueError("A recipe host cannot run both DNS roles")
    if "platform_lxc" in membership and "os_ubuntu" not in membership:
        if "svc_connector" in membership:
            components.append("connector")
        if "svc_github_runner" in membership:
            components.append("github-runner")
    if "svc_gameap_daemon" in membership:
        if "svc_gameap_panel" in membership:
            raise ValueError("GameAP Panel and Daemon require separate hosts")
        components.append("gameap-daemon")
    if "svc_yomiage" in membership and "os_ubuntu" not in membership:
        components.append("yomiage")
    if host.get("application_services"):
        components.append("applications")
    if "svc_zabbix_agent" in membership:
        components.append("restored-agent" if "svc_zabbix_restored" in membership else "monitoring")
    return components


def select(name, hostvars, groups, servers):
    if name in groups or name not in groups["default"]:
        raise ValueError("expected a managed host")
    host = hostvars[name]
    address = host["ansible_host"]
    if (sum(hostvars[other].get("ansible_host") == address for other in groups["all"]) != 1
            or host.get("ansible_host_key_checking") is not True
            or host.get("ansible_connection", "ssh") != "ssh"):
        raise ValueError("ambiguous address or unverified connection")

    server = next((item for item in servers if item.name == name), None)
    membership = host["group_names"]
    components = service_components(host, membership)
    if name in groups.get("os_ubuntu", []):
        if (server or name not in UBUNTU or address != UBUNTU[name][0] or host["os_distribution"] != "Ubuntu"
                or any(key in host for key in ("proxmox_vmid", "physical_uuid"))):
            raise ValueError("conflicting Ubuntu and Fedora assignments")
        legacy = [component for group, component in host["ubuntu_components"].items()
                  if name in groups.get(group, [])]
        return {"address": address, "platform": "ubuntu", "components": legacy + components}

    if name in FEDORA_LXC:
        ct = FEDORA_LXC[name]
        if (server or name in UBUNTU or address != ct.address or host["os_distribution"] != "Fedora"
                or host.get("lxc_mac") != ct.mac or host.get("proxmox_vmid") != ct.vmid
                or str(host["fedora_release"]) != str(ct.release) or "physical_uuid" in host
                or not {"platform_lxc", "provider_proxmox", ct.zone} <= set(membership)
                or set(membership) & {"platform_vm", "platform_physical", "control_plane_nodes",
                                      "svc_mysql", "mysql_router_clients", "svc_zabbix_server"}):
            raise ValueError("unexpected container allocation")
        return {"address": address, "platform": "lxc", "mac": ct.mac,
                "components": ["restored-agent" if c == "monitoring" else c for c in components]}

    if not server or address != server.address or host["os_distribution"] != "Fedora":
        raise ValueError("missing or conflicting allocation")
    if host.get("services_gameap_daemon_install_only", False) is not server.recipe.install_only:
        raise ValueError("conflicting GameAP installation policy")
    result = {"address": address, "components": components}
    expected = {"default", server.zone, *server.groups}
    if {"svc_zabbix_server", "svc_zabbix_restored", "svc_zabbix_mysql"}.intersection(server.groups):
        expected.add("svc_zabbix_agent")
    if isinstance(server, Guest):
        expected.update(("provider_proxmox", "platform_vm"))
        if server.controller:
            expected.add("control_plane_nodes")
        if host["proxmox_vmid"] != server.vmid or "physical_uuid" in host:
            raise ValueError("unexpected VM identity")
        release = server.template.release
        result["platform"] = "vm"
    else:
        expected.add("platform_physical")
        release = server.release
        if UUID(host["physical_uuid"]) != UUID(server.uuid) or "proxmox_vmid" in host:
            raise ValueError("unexpected hardware identity")
        result.update(platform="physical", machine_id=str(UUID(server.uuid)))
    if set(membership) != expected or str(host["fedora_release"]) != str(release):
        raise ValueError("unexpected groups or release")
    return result


def target(name):
    init_plugin_loader()
    loader = DataLoader()
    inventory = InventoryManager(loader=loader, sources=["inventories/default/hosts.py"])
    variables = VariableManager(loader=loader, inventory=inventory)
    hostvars = HostVars(inventory, variables, loader)
    return select(name, hostvars, inventory.get_groups_dict(), SERVERS)


if __name__ == "__main__":
    print(json.dumps(target(sys.argv[1])))
