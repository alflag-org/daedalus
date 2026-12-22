from inventories.default import services
from inventories.default.lifecycles import STANDARD
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

CONTROL = Recipe(
    machine=vm(cores=2, memory_mib=2048, disk_gib=50, cpu_model="x86-64-v3", controller=True),
    lifecycle=STANDARD,
    operations=(services.MYSQL_ROUTER, services.CLOUDFLARE_SSH),
)
