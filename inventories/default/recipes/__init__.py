"""Select by the registered family. Imported guests still use their original numbered names."""

from dataclasses import replace
import re

from inventories.default import assignments

from . import (
    app, check, connector, control, dns_authoritative, dns_recursive, game_control,
    game_node, log, monitor, mysql_shared, runner, web_mcplay, workbench,
)

# This order controls service rollout across families. Only load reviewed recipes.
RECIPES = {
    module.__name__.rsplit(".", 1)[-1].replace("_", "-"): module.RECIPE
    for module in (
        workbench, connector, runner, dns_authoritative, dns_recursive, control,
        mysql_shared, app, web_mcplay, game_control, game_node, monitor, log,
    )
}

RECIPES.update({"check-vm": check.VM, "check-lxc": check.LXC})


# Keep the guest type from Registry while replacing one existing member at a time.
IMPORTED_CONTAINERS = {
    "mysql-shared": mysql_shared.LXC, "monitor": monitor.LXC, "log": log.LXC,
    "app": app.LXC, "game-control": game_control.LXC, "game-node": game_node.LXC,
}


def build_recipe(recipe):
    return replace(recipe, assignments=tuple(
        assignments.ZABBIX_BUILD_AGENT if item is assignments.ZABBIX_RESTORED_AGENT else item
        for item in recipe.assignments
    ))


# Keep Ansible batch order independent of membership. Unlisted families follow in inventory order.
GROUP_ORDER = {
    "platform_lxc": ("runner", "dns-recursive", "dns-authoritative"),
    "cloudflare_ssh_targets": ("connector", "workbench", "dns-recursive"),
    "svc_zabbix_agent": ("connector", "dns-authoritative", "dns-recursive", "runner"),
}


def legacy_family(name):
    match = re.fullmatch(r"(.+?)[0-9]+", name)
    return match[1] if match else None


def members(placements, providers):
    by_family = {key: [] for key in RECIPES}
    for host in placements:
        key = host.build["family"] if host.build else legacy_family(host.name)
        if key not in by_family:
            raise ValueError("no recipe for the requested host family")
        by_family[key].append(host)

    result = []
    for key, hosts in by_family.items():
        for host in sorted(hosts, key=lambda item: item.name):
            recipe = build_recipe(RECIPES[key]) if host.build else RECIPES[key]
            if not host.build and host.kind == "lxc":
                recipe = IMPORTED_CONTAINERS.get(key, recipe)
            server = recipe.machine(host, host.provider(providers))
            if host.build:
                root = "scsi0" if host.kind == "qemu" else "rootfs"
                server = replace(server, build_id=host.build["id"], build_family=key,
                                 root_volume=next((d["volume"] for d in host.build["disks"] if d["slot"] == root), None))
            recipe.check_placement(server)
            result.append((server, recipe))
    return result
