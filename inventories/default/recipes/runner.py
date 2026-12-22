from inventories.default.components import Recipe
from inventories.default.machines import FedoraLXC

SERVERS = (
    FedoraLXC(
        name="runner01", address="10.10.20.64", zone="infra",
        recipe=Recipe(components=("foundation", "github-runner", "restored-agent")),
        vmid=140, mac="bc:24:11:d5:ae:22", release=45,
    ),
)
