from inventories.default.components import Recipe
from inventories.default.machines import FedoraLXC, Service

RUNNER = Service(
    name="github-runner",
    recipe=Recipe(components=("foundation", "github-runner", "restored-agent")),
    members=(
        FedoraLXC(
            name="runner01", address="10.10.20.64", zone="infra",
            vmid=140, mac="bc:24:11:d5:ae:22", release=45,
        ),
    ),
)
