from inventories.default import services
from inventories.default.lifecycles import STANDARD
from inventories.default.placements import container
from inventories.default.recipe import Recipe

CONNECTOR = Recipe(
    machine=container,
    lifecycle=STANDARD,
    services=(services.CONNECTOR,),
    operations=(services.CLOUDFLARE_SSH,),
)
