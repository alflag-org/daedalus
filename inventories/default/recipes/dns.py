from inventories.default.components import Recipe
from inventories.default.machines import FedoraLXC

AUTHORITATIVE = (
    FedoraLXC(
        name="dns-authoritative01", address="10.10.20.242", zone="infra",
        operation_groups=("cloudflare_ssh_targets",),
        recipe=Recipe(components=("foundation", "dns-authoritative", "restored-agent")),
        vmid=137, mac="bc:24:11:99:2d:2f", release=45,
    ),
    FedoraLXC(
        name="dns-authoritative02", address="10.10.20.243", zone="infra",
        operation_groups=("cloudflare_ssh_targets",),
        recipe=Recipe(components=("foundation", "dns-authoritative", "restored-agent")),
        vmid=136, mac="bc:24:11:25:7d:dd", release=45,
    ),
)

RECURSIVE = (
    FedoraLXC(
        name="dns-recursive01", address="10.10.20.240", zone="infra",
        operation_groups=("cloudflare_ssh_targets",),
        recipe=Recipe(components=("foundation", "dns-recursive", "restored-agent")),
        vmid=135, mac="bc:24:11:17:7b:f5", release=45,
    ),
    FedoraLXC(
        name="dns-recursive02", address="10.10.20.241", zone="infra",
        operation_groups=("cloudflare_ssh_targets",),
        recipe=Recipe(components=("foundation", "dns-recursive", "restored-agent")),
        vmid=134, mac="bc:24:11:25:cc:d6", release=45,
    ),
)
