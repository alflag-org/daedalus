from inventories.default import services
from inventories.default.machines import FedoraLXC
from inventories.default.recipe import Recipe

RUNNER = Recipe(
    before=("foundation",),
    apply=(services.GITHUB_RUNNER,),
    after=("restored-agent",),
    members=(
        FedoraLXC(
            name="runner01", address="10.10.20.64", zone="infra",
            vmid=140, mac="bc:24:11:d5:ae:22", release=45,
        ),
    ),
)
