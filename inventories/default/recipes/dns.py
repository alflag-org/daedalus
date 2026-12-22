from functools import partial

from inventories.default.components import Recipe
from inventories.default.machines import FedoraLXC, Service

container = partial(FedoraLXC, zone="infra", release=45)

AUTHORITATIVE = Service(
    name="dns-authoritative",
    recipe=Recipe(components=("foundation", "dns-authoritative", "restored-agent")),
    operation_groups=("cloudflare_ssh_targets",),
    members=(
        container(name="dns-authoritative01", address="10.10.20.242", vmid=137, mac="bc:24:11:99:2d:2f"),
        container(name="dns-authoritative02", address="10.10.20.243", vmid=136, mac="bc:24:11:25:7d:dd"),
    ),
)

RECURSIVE = Service(
    name="dns-recursive",
    recipe=Recipe(components=("foundation", "dns-recursive", "restored-agent")),
    operation_groups=("cloudflare_ssh_targets",),
    members=(
        container(name="dns-recursive01", address="10.10.20.240", vmid=135, mac="bc:24:11:17:7b:f5"),
        container(name="dns-recursive02", address="10.10.20.241", vmid=134, mac="bc:24:11:25:cc:d6"),
    ),
)
