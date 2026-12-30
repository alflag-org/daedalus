from talos import MountPoint

from inventories.default.assignments import (
    ATLAS_HOST,
    AUTOMATIC_UPDATES,
    GAMEAP_DAEMON,
    MYSQL_ROUTER_GROUP,
    OPERATOR,
    OS_BASE,
    QEMU_GUEST_AGENT,
    SSH_SERVER,
    VALKEY,
    VECTOR_AGENT,
    ZABBIX_RESTORED_AGENT,
)
from inventories.default.placements import Disk, vm
from inventories.default.recipe import Recipe


def game_node(host, provider):
    if host.name != "game-node01" or host.vmid != 132 or host.build:
        raise ValueError("no retained game volume for this guest")
    disk = Disk(
        storage="local-lvm", size_gib=200, path="/srv/gameap", serial="gameap-game-node01",
        volume_id="local-lvm:vm-132-disk-1", uuid="74b86e7d-47d7-445f-8c96-b842d3556ef5",
        discard=True, iothread=True, ssd=True, retain=True,
    )
    return vm(cores=4, memory_mib=16384, disk_gib=20, cpu_model="x86-64-v3", disks=(disk,))(host, provider)


RECIPE = Recipe(
    machine=game_node,
    assignments=(
        OS_BASE,
        AUTOMATIC_UPDATES,
        QEMU_GUEST_AGENT,
        OPERATOR,
        ATLAS_HOST,
        SSH_SERVER,
        VECTOR_AGENT,
        MYSQL_ROUTER_GROUP,
        GAMEAP_DAEMON,
        VALKEY,
        ZABBIX_RESTORED_AGENT,
    ),
)

GAME_MOUNT = MountPoint(storage="local-lvm", size_gib=200, path="/srv/gameap",
                        volume_id="local-lvm:vm-156-disk-1", retain=True)
LXC = RECIPE.for_container(cores=4, memory_mib=16384, disk_gib=20, mounts=(GAME_MOUNT,))
