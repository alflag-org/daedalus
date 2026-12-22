from functools import partial

from inventories.default import services
from inventories.default.machines import FedoraLXC
from inventories.default.recipe import Recipe

container = partial(FedoraLXC, zone="infra", release=45)

AUTHORITATIVE = Recipe(
    before=("foundation",),
    apply=(services.DNS_AUTHORITATIVE,),
    after=("restored-agent",),
    operations=(services.CLOUDFLARE_SSH,),
    members=(
        container(name="dns-authoritative01", address="10.10.20.242", vmid=137, mac="bc:24:11:99:2d:2f"),
        container(name="dns-authoritative02", address="10.10.20.243", vmid=136, mac="bc:24:11:25:7d:dd"),
    ),
)

RECURSIVE = Recipe(
    before=("foundation",),
    apply=(services.DNS_RECURSIVE,),
    after=("restored-agent",),
    operations=(services.CLOUDFLARE_SSH,),
    members=(
        container(name="dns-recursive01", address="10.10.20.240", vmid=135, mac="bc:24:11:17:7b:f5"),
        container(name="dns-recursive02", address="10.10.20.241", vmid=134, mac="bc:24:11:25:cc:d6"),
    ),
)
