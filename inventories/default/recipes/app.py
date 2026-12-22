from inventories.default import services
from inventories.default.machines import FEDORA, Guest, PROXMOX
from inventories.default.recipe import Recipe

APP = Recipe(
    before=("foundation",),
    apply=(services.YOMIAGE,),
    after=("restored-agent",),
    members=(
        Guest(
            name="app01", address="10.10.21.21", zone="infra",
            provider=PROXMOX, template=FEDORA, vmid=142, bridge="vmbr0", tagged=True,
            cores=2, memory_mib=1024, disk_gib=30,
        ),
    ),
)
