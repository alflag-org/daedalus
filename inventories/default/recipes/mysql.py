from functools import partial

from inventories.default.components import Recipe
from inventories.default.machines import FEDORA, Guest, PROXMOX, Service

database = partial(
    Guest, zone="infra", provider=PROXMOX, template=FEDORA, bridge="vmbr0", tagged=True,
    cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
)

SHARED = Service(
    name="mysql-shared",
    recipe=Recipe(components=("foundation", "restored-agent")),
    operation_groups=("svc_mysql", "svc_zabbix_mysql", "cloudflare_ssh_targets"),
    members=(
        database(name="mysql-shared01", address="10.10.20.221", vmid=144),
        database(name="mysql-shared02", address="10.10.20.222", vmid=145),
    ),
)
