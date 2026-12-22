from inventories.default.assignments import GITHUB_RUNNER, ZABBIX_AGENT_EXISTING_PSK
from inventories.default.placements import container
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=container,
    assignments=(GITHUB_RUNNER, ZABBIX_AGENT_EXISTING_PSK),
)
