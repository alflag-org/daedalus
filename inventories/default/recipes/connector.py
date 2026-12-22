from inventories.default.components import Recipe
from inventories.default.machines import FedoraLXC

SERVERS = (
    FedoraLXC(
        name="connector01", address="10.10.20.41", zone="infra",
        operation_groups=("cloudflare_ssh_targets",),
        recipe=Recipe(components=("foundation", "connector", "restored-agent")),
        vmid=139, mac="bc:24:11:d7:06:71", release=45,
    ),
    FedoraLXC(
        name="connector02", address="10.10.20.42", zone="infra",
        operation_groups=("cloudflare_ssh_targets",),
        recipe=Recipe(components=("foundation", "connector", "restored-agent")),
        vmid=138, mac="bc:24:11:e1:38:0d", release=45,
    ),
)
