from inventories.default.components import Recipe
from inventories.default.machines import FEDORA, Guest, PROXMOX, Service

PANEL = Service(
    name="gameap-panel",
    recipe=Recipe(components=("foundation", "restored-agent")),
    operation_groups=("svc_gameap_panel",),
    members=(
        Guest(
            name="game-control01", address="10.10.20.63", zone="infra",
            provider=PROXMOX, template=FEDORA, vmid=141, bridge="vmbr0", tagged=True,
            cores=2, memory_mib=2048, disk_gib=30,
        ),
    ),
)

DAEMON = Service(
    name="gameap-daemon",
    recipe=Recipe(components=("foundation", "gameap-daemon", "restored-agent"), install_only=True),
    members=(
        Guest(
            name="game-node01", address="10.10.20.65", zone="infra",
            provider=PROXMOX, template=FEDORA, vmid=132, bridge="vmbr0", tagged=True,
            cores=4, memory_mib=8192, disk_gib=20,
        ),
    ),
)
