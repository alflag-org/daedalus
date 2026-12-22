from inventories.default.components import Recipe
from inventories.default.machines import Ubuntu, Service

WORKBENCH = Service(
    name="workbench",
    recipe=Recipe(components=("foundation", "monitoring")),
    operation_groups=("mysql_router_clients", "svc_workbench", "cloudflare_ssh_targets"),
    members=(
        Ubuntu(
            name="workbench01", address="10.10.20.61", zone="infra",
        ),
    ),
)
