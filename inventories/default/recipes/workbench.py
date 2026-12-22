from inventories.default import services
from inventories.default.machines import Ubuntu
from inventories.default.recipe import Recipe

WORKBENCH = Recipe(
    before=("foundation",),
    after=("monitoring",),
    operations=(services.MYSQL_ROUTER, services.WORKBENCH, services.CLOUDFLARE_SSH),
    members=(
        Ubuntu(
            name="workbench01", address="10.10.20.61", zone="infra",
        ),
    ),
)
