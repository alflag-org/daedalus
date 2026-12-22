from inventories.default import services
from inventories.default.machines import FEDORA, Guest, PROXMOX
from inventories.default.recipe import Recipe

MONITOR = Recipe(
    before=("foundation",),
    apply=(services.ZABBIX_SERVER,),
    members=(
        Guest(
            name="monitor02", address="10.10.20.250", zone="infra",
            provider=PROXMOX, template=FEDORA, vmid=133, bridge="vmbr0", tagged=True,
            cores=4, memory_mib=4096, disk_gib=50,
        ),
    ),
)
