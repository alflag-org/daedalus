from inventories.default.components import Recipe
from inventories.default.machines import FEDORA, Guest, PROXMOX, Service

APP = Service(
    name="app",
    recipe=Recipe(components=("foundation", "yomiage", "applications", "restored-agent")),
    members=(
        Guest(
            name="app01", address="10.10.21.21", zone="infra",
            provider=PROXMOX, template=FEDORA, vmid=142, bridge="vmbr0", tagged=True,
            cores=2, memory_mib=1024, disk_gib=30,
        ),
    ),
)
