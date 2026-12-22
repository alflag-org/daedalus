from inventories.default import services
from inventories.default.lifecycles import ENROLLED
from inventories.default.placements import ubuntu
from inventories.default.recipe import Recipe

WORKBENCH = Recipe(
    machine=ubuntu,
    lifecycle=ENROLLED,
    operations=(services.MYSQL_ROUTER, services.WORKBENCH, services.CLOUDFLARE_SSH),
)
