from inventories.default.components import Recipe
from inventories.default.machines import FEDORA, Guest, PROXMOX

SERVERS = (
    Guest(
        name="game-control01", address="10.10.20.63", zone="infra",
        operation_groups=("svc_gameap_panel",),
        recipe=Recipe(components=("foundation", "restored-agent")),
        provider=PROXMOX, template=FEDORA, vmid=141, bridge="vmbr0", tagged=True,
        cores=2, memory_mib=2048, disk_gib=30,
    ),
    Guest(
        name="game-node01", address="10.10.20.65", zone="infra",
        recipe=Recipe(components=("foundation", "gameap-daemon", "restored-agent"), install_only=True),
        provider=PROXMOX, template=FEDORA, vmid=132, bridge="vmbr0", tagged=True,
        cores=4, memory_mib=8192, disk_gib=20,
    ),
)
