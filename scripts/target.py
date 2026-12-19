"""Select one host using the same inventory and provider projection as Talos deployment."""

import json
from pathlib import Path
import sys

from ansible.inventory.manager import InventoryManager
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import init_plugin_loader
from ansible.template import Templar
from ansible.vars.hostvars import HostVars
from ansible.vars.manager import VariableManager
import yaml

from roles.components.talos.filter_plugins.cloud import providers, service_components


def select(name, hostvars, groups, deployed, project):
    if name in groups or name not in groups["default"]:
        raise ValueError("expected a managed host")
    host = hostvars[name]
    address = host["ansible_host"]
    if (sum(hostvars[other].get("ansible_host") == address for other in groups["all"]) != 1
            or host.get("ansible_host_key_checking") is not True
            or host.get("ansible_connection", "ssh") != "ssh"):
        raise ValueError("ambiguous address or unverified connection")

    if name in groups.get("os_ubuntu", []):
        if (host["os_distribution"] != "Ubuntu"
                or any(key in host for key in ("proxmox_vm", "physical_uuid", "talos_recipe"))
                or any(name in p.get("cloud", {}).get("vms", {}) or name in p.get("machines", {})
                       for p in deployed.values())):
            raise ValueError("conflicting Ubuntu and Talos assignments")
        components = [component for group, component in host["ubuntu_components"].items()
                      if name in groups.get(group, [])]
        components.extend(service_components(host, host["group_names"]))
        return {"address": address, "platform": "ubuntu", "components": components}

    # Rebuild the complete deployment, including template generation and network
    # settings. Never silently converge a guest against a stale controller.
    if "proxmox_vm" not in host and "physical_uuid" not in host:
        raise ValueError("missing Fedora allocation")
    expected = project()
    if expected != deployed:
        raise ValueError("controller and inventory disagree")
    if "physical_uuid" in host:
        machine = expected["physical"]["machines"][name]
        platform = "physical"
    else:
        machine = expected[host["proxmox_vm"]["provider"]]["cloud"]["vms"][name]
        platform = "vm"
    return {
        "address": address,
        "platform": platform,
        "components": machine["operations"]["components"],
        "machine_id": machine.get("uuid"),
    }


def target(name):
    init_plugin_loader()
    loader = DataLoader()
    inventory = InventoryManager(loader=loader, sources=["inventories/default/hosts.yml"])
    variables = VariableManager(loader=loader, inventory=inventory)
    hostvars = HostVars(inventory, variables, loader)
    groups = inventory.get_groups_dict()
    config = Path("/etc/talos/config.yml")
    deployed = yaml.safe_load(config.read_text())["providers"] if config.exists() else {}

    def project():
        (controller,) = groups["control_plane_nodes"]
        settings = variables.get_vars(host=inventory.get_host(controller))
        template = Templar(loader=loader, variables=settings)
        key = Path(hostvars[controller]["talos_operator_key_file"])
        return providers(
            settings["talos_config"]["providers"], settings["fedora_images"], hostvars, groups,
            template.template(settings["network_dns_resolvers"]),
            key.read_text().strip() if key.is_file() else "",
        )

    return select(name, hostvars, groups, deployed, project)


if __name__ == "__main__":
    print(json.dumps(target(sys.argv[1])))
