from functools import partial

from inventories.default import services
from inventories.default.machines import FEDORA, Guest, PROXMOX
from inventories.default.recipe import Recipe

database = partial(
    Guest, zone="infra", provider=PROXMOX, template=FEDORA, bridge="vmbr0", tagged=True,
    cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
)

SHARED = Recipe(
    before=("foundation",),
    after=("restored-agent",),
    operations=(services.MYSQL_SHARED, services.CLOUDFLARE_SSH),
    members=(
        database(name="mysql-shared01", address="10.10.20.221", vmid=144),
        database(name="mysql-shared02", address="10.10.20.222", vmid=145),
    ),
)
