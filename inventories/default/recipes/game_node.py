from inventories.default import services
from inventories.default.lifecycles import STANDARD
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=4, memory_mib=8192, disk_gib=20),
    lifecycle=STANDARD,
    services=(services.GAMEAP_DAEMON,),
    install_only=True,
)
