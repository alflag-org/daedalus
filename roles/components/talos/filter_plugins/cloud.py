"""Project opted-in machine allocations and service bindings for Talos."""

from ipaddress import IPv4Address, IPv4Interface
from uuid import UUID

from ansible.errors import AnsibleFilterError


def operations(host, membership):
    components = []
    if "svc_dns_recursive" in membership:
        components.append("dns-recursive")
    if "svc_dns_authoritative" in membership:
        components.append("dns-authoritative")
    if len(components) > 1:
        raise AnsibleFilterError("A recipe host cannot run both DNS roles")
    if host.get("application_services"):
        components.append("applications")
    if "svc_zabbix_agent" in membership:
        components.append("monitoring")
    recipe = host.get("talos_recipe")
    if (not isinstance(recipe, dict)
            or set(recipe) - {"on_create", "services", "monitoring", "lifecycle"}
            or not isinstance(recipe.get("services"), dict)):
        raise AnsibleFilterError("Declare a Talos recipe with explicit service bindings")
    goal = recipe.get("on_create", "standby")
    if goal not in ("standby", "serving") or (goal == "serving" and not recipe["services"]):
        raise AnsibleFilterError("Select standby or declare services for initial admission")
    if "monitoring" in components and not recipe.get("monitoring"):
        raise AnsibleFilterError("Agent enrollment requires a monitoring command")
    if "physical_uuid" in host and "lifecycle" in recipe:
        raise AnsibleFilterError("VM lifecycle operations require a VM allocation")
    policy = {**recipe, "components": components}
    if any(component.startswith("dns-") for component in components):
        policy["dns_zone"] = host["talos_dns_probe_zone"]
    return policy


def cloud_config(templates, images, hostvars, groups, dns, public_key):
    result = {"templates": {}, "vms": {}}
    for name, entry in templates.items():
        if set(entry) != {"release", "node", "storage", "import_storage", "vmid"}:
            raise AnsibleFilterError(f"{name} has invalid template fields")
        release = str(entry["release"])
        if release not in images:
            raise AnsibleFilterError(f"{name} selects an unreviewed Fedora release")
        result["templates"][name] = {
            **entry,
            **images[release],
            "release": int(release),
        }

    used = {}
    for name in groups["all"]:
        host = hostvars[name]
        if "ansible_host" in host:
            used.setdefault(str(host["ansible_host"]), []).append(name)

    machines = {}
    identities = set()
    for name in groups["all"]:
        host = hostvars[name]
        if "proxmox_vm" not in host and "physical_uuid" not in host:
            continue
        membership = {group for group, members in groups.items() if name in members}
        if (
            host.get("os_distribution") != "Fedora"
            or "default" not in membership
            or membership.intersection(
                {
                    "os_ubuntu",
                    "control_plane_nodes",
                    "platform_lxc",
                    "svc_mysql",
                    "mysql_router_clients",
                    "svc_zabbix_server",
                }
            )
        ):
            raise AnsibleFilterError(f"{name} is not a new Fedora target")
        if len(membership.intersection({"mgmt", "infra", "dmz"})) != 1:
            raise AnsibleFilterError(f"{name} requires exactly one network zone")
        policy = operations(host, membership)
        if "physical_uuid" in host:
            try:
                uuid = UUID(str(host["physical_uuid"]))
                ip = str(IPv4Address(host["ansible_host"]))
            except (KeyError, ValueError):
                raise AnsibleFilterError(f"{name} needs a machine UUID and IPv4 address") from None
            if (not uuid.int or uuid in identities or used[ip] != [name] or "proxmox_vm" in host
                    or "platform_physical" not in membership
                    or membership.intersection({"platform_vm", "provider_proxmox"})):
                raise AnsibleFilterError(f"{name} has a conflicting physical allocation")
            identities.add(uuid)
            machines[name] = {"uuid": str(uuid), "address": ip, "operations": policy}
            continue
        if not {"provider_proxmox", "platform_vm"} <= membership or "platform_physical" in membership:
            raise AnsibleFilterError(f"{name} requires a Proxmox VM")
        allocation = host["proxmox_vm"]
        if set(allocation) != {
            "template",
            "vmid",
            "cores",
            "memory_mib",
            "disk_gib",
            "bridge",
        }:
            raise AnsibleFilterError(f"{name} has invalid Proxmox allocation fields")
        template = result["templates"].get(allocation["template"])
        if not template or str(template["release"]) != str(host["fedora_release"]):
            raise AnsibleFilterError(f"{name} requires a matching Fedora template")
        iface = IPv4Interface(host["network_address"])
        if str(iface.ip) != str(host["ansible_host"]) or used[str(iface.ip)] != [name]:
            raise AnsibleFilterError(f"{name} has a conflicting inventory address")
        if len(public_key.splitlines()) != 1 or not public_key.startswith(
            ("ssh-ed25519 ", "ssh-rsa ")
        ):
            raise AnsibleFilterError(
                "Select one operator SSH public key for Cloud-Init"
            )
        result["vms"][name] = {
            **allocation,
            "address": str(iface),
            "gateway": host["network_gateway"],
            "dns": list(dns),
            "ssh_key": public_key,
            "operations": policy,
        }
    return {"cloud": result, "machines": machines}


class FilterModule:
    def filters(self):
        return {"talos_cloud_config": cloud_config}
