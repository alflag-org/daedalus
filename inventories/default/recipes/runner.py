from inventories.default.assignments import FOUNDATION, GITHUB_RUNNER, ZABBIX_RESTORED_AGENT
from inventories.default.placements import container
from inventories.default.recipe import Recipe

RECIPE = Recipe(
    machine=container,
    assignments=(
        FOUNDATION,
        GITHUB_RUNNER,
        ZABBIX_RESTORED_AGENT,
    ),
)
