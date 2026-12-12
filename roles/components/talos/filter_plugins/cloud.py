"""Translate explicit VM allocations from Ansible inventory into Talos inputs."""

from ipaddress import IPv4Interface

from ansible.errors import AnsibleFilterError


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

    for name in groups["all"]:
        host = hostvars[name]
        if "proxmox_vm" not in host:
            continue
        allocation = host["proxmox_vm"]
        membership = {group for group, members in groups.items() if name in members}
        if (
            host.get("os_distribution") != "Fedora"
            or not {"provider_proxmox", "platform_vm", "default"} <= membership
            or membership.intersection(
                {
                    "os_ubuntu",
                    "platform_lxc",
                    "svc_mysql",
                    "mysql_router_clients",
                    "svc_zabbix_server",
                }
            )
        ):
            raise AnsibleFilterError(f"{name} is not a new Fedora VM")
        if len(membership.intersection({"mgmt", "infra", "dmz"})) != 1:
            raise AnsibleFilterError(f"{name} requires exactly one network zone")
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
        }
    return result


class FilterModule:
    def filters(self):
        return {"talos_cloud_config": cloud_config}
