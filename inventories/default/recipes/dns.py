from inventories.default import services
from inventories.default.lifecycles import STANDARD
from inventories.default.placements import container
from inventories.default.recipe import Recipe

AUTHORITATIVE = Recipe(
    machine=container,
    lifecycle=STANDARD,
    services=(services.DNS_AUTHORITATIVE,),
    operations=(services.CLOUDFLARE_SSH,),
)

RECURSIVE = Recipe(
    machine=container,
    lifecycle=STANDARD,
    services=(services.DNS_RECURSIVE,),
    operations=(services.CLOUDFLARE_SSH,),
)
