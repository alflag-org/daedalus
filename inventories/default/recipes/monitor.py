from inventories.default import services
from inventories.default.lifecycles import BASE
from inventories.default.placements import vm
from inventories.default.recipe import Recipe

MONITOR = Recipe(
    machine=vm(cores=4, memory_mib=4096, disk_gib=50),
    lifecycle=BASE,
    services=(services.ZABBIX_SERVER,),
)
