from inventories.default.components import Recipe
from inventories.default.machines import FEDORA, Guest, PROXMOX

SERVERS = (
    Guest(
        name="mysql-shared01", address="10.10.20.221", zone="infra",
        operation_groups=("svc_mysql", "svc_zabbix_mysql", "cloudflare_ssh_targets"),
        recipe=Recipe(components=("foundation", "restored-agent")),
        provider=PROXMOX, template=FEDORA, vmid=144, bridge="vmbr0", tagged=True,
        cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
    ),
    Guest(
        name="mysql-shared02", address="10.10.20.222", zone="infra",
        operation_groups=("svc_mysql", "svc_zabbix_mysql", "cloudflare_ssh_targets"),
        recipe=Recipe(components=("foundation", "restored-agent")),
        provider=PROXMOX, template=FEDORA, vmid=145, bridge="vmbr0", tagged=True,
        cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3",
    ),
)
