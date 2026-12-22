from inventories.default.components import Recipe
from inventories.default.machines import FEDORA, Guest, PROXMOX, Ubuntu

CONTROLLER = Guest(
    name="control01", address="10.10.20.62", zone="infra", controller=True,
    operation_groups=("mysql_router_clients", "cloudflare_ssh_targets"),
    recipe=Recipe(components=("foundation", "restored-agent")),
    provider=PROXMOX, template=FEDORA, vmid=146, bridge="vmbr0", tagged=True,
    cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
)

WORKBENCH = Ubuntu(
    name="workbench01", address="10.10.20.61", zone="infra",
    operation_groups=("mysql_router_clients", "svc_workbench", "cloudflare_ssh_targets"),
    recipe=Recipe(components=("foundation", "monitoring")),
)
