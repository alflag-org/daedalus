from inventories.default.components import Recipe
from inventories.default.machines import FEDORA, Guest, PROXMOX, Service

CONTROL = Service(
    name="control",
    recipe=Recipe(components=("foundation", "restored-agent")),
    operation_groups=("mysql_router_clients", "cloudflare_ssh_targets"),
    members=(
        Guest(
            name="control01", address="10.10.20.62", zone="infra", controller=True,
            provider=PROXMOX, template=FEDORA, vmid=146, bridge="vmbr0", tagged=True,
            cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
        ),
    ),
)
