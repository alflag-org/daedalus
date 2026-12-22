from inventories.default import services
from inventories.default.lifecycles import STANDARD
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=vm(cores=2, memory_mib=2048, disk_gib=30),
    lifecycle=STANDARD,
    operations=(services.GAMEAP_PANEL,),
)
