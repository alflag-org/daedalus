from inventories.default import services
from inventories.default.machines import FEDORA, Guest, PROXMOX
from inventories.default.recipe import Recipe

CONTROL = Recipe(
    before=("foundation",),
    after=("restored-agent",),
    operations=(services.MYSQL_ROUTER, services.CLOUDFLARE_SSH),
    members=(
        Guest(
            name="control01", address="10.10.20.62", zone="infra", controller=True,
            provider=PROXMOX, template=FEDORA, vmid=146, bridge="vmbr0", tagged=True,
            cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
        ),
    ),
)
