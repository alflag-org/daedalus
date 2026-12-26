"""Disposable baseline guests exercising the actual logging and monitoring path."""

from inventories.default.assignments import (
    ATLAS_HOST, AUTOMATIC_UPDATES, OPERATOR, OS_BASE, QEMU_GUEST_AGENT, SSH_SERVER,
    VECTOR_AGENT, ZABBIX_RESTORED_AGENT,
)
from inventories.default.placements import container, vm
from inventories.default.recipe import Recipe

BASE = (OS_BASE, AUTOMATIC_UPDATES)
SERVICES = (OPERATOR, ATLAS_HOST, SSH_SERVER, VECTOR_AGENT, ZABBIX_RESTORED_AGENT)
VM = Recipe(machine=vm(cores=2, memory_mib=2048, disk_gib=20),
            assignments=(*BASE, QEMU_GUEST_AGENT, *SERVICES))
LXC = Recipe(machine=container, assignments=(*BASE, *SERVICES))
