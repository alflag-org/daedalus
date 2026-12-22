from inventories.default import services
from inventories.default.machines import FEDORA, Guest, PROXMOX
from inventories.default.recipe import Recipe

PANEL = Recipe(
    before=("foundation",),
    after=("restored-agent",),
    operations=(services.GAMEAP_PANEL,),
    members=(
        Guest(
            name="game-control01", address="10.10.20.63", zone="infra",
            provider=PROXMOX, template=FEDORA, vmid=141, bridge="vmbr0", tagged=True,
            cores=2, memory_mib=2048, disk_gib=30,
        ),
    ),
)

DAEMON = Recipe(
    before=("foundation",),
    apply=(services.GAMEAP_DAEMON,),
    after=("restored-agent",),
    install_only=True,
    members=(
        Guest(
            name="game-node01", address="10.10.20.65", zone="infra",
            provider=PROXMOX, template=FEDORA, vmid=132, bridge="vmbr0", tagged=True,
            cores=4, memory_mib=8192, disk_gib=20,
        ),
    ),
)
