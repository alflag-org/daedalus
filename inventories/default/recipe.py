"""Resolve the ordered configuration and explicit operation targets for each member."""

from dataclasses import dataclass, field

from talos import HAProxyBinding, OperationError, Recipe as TalosRecipe, Route, VerifiedHost

from inventories.default.components import COMPONENTS
from inventories.default.machines import FedoraLXC, Guest, OPERATION_GROUPS, Server, Ubuntu
from inventories.default.services import Operation, Service
from scripts.dns_probe import probe_dns, validate_zone


@dataclass(frozen=True, kw_only=True)
class Recipe(TalosRecipe):
    members: tuple[Server, ...]
    before: tuple[str, ...] = ("foundation",)
    apply: tuple[Service, ...] = ()
    after: tuple[str, ...] = ()
    operations: tuple[Operation, ...] = ()
    # Talos reserves "services" for traffic bindings.
    services: dict[str, Route | HAProxyBinding] = field(default_factory=dict)
    install_only: bool = False
    probe_zone: str = "srv.alflag.internal."

    @property
    def selectors(self):
        names = [service.name for service in self.apply]
        return names + [op.prepare_as for op in self.operations if op.prepare_as]

    def components_for(self, name=None):
        if name is not None and name not in self.selectors:
            raise ValueError(f"service not assigned: {name}")
        selected = (service for service in self.apply if name is None or service.name == name)
        steps = tuple(step for service in selected for step in service.components)
        return self.before + steps + self.after

    @property
    def components(self):
        return self.components_for()

    @property
    def operation_groups(self):
        return tuple(dict.fromkeys(group for op in self.operations for group in op.groups))

    def __post_init__(self):
        if not self.members:
            raise ValueError("a recipe needs at least one member")
        if len(set(self.selectors)) != len(self.selectors):
            raise ValueError("duplicate service assignment")
        if not set(self.operation_groups) <= OPERATION_GROUPS:
            raise ValueError("assign routine services through the recipe")
        steps = self.components
        if not steps or steps[0] != "foundation" or len(steps) != len(set(steps)):
            raise ValueError("start with foundation and run each component once")
        unknown = set(steps) - COMPONENTS.keys()
        if unknown:
            raise ValueError(f"unknown components: {sorted(unknown)}")
        if "dns-recursive" in steps and "dns-authoritative" in steps:
            raise ValueError("choose one DNS role")
        # A run for a co-located service would skip the Runner role's isolation checks.
        if "github-runner" in steps and (
            set(steps) - {"foundation", "github-runner", "restored-agent", "monitoring"}
            or set(self.operation_groups) - {"cloudflare_ssh_targets"}
        ):
            raise ValueError("GitHub Runner requires a dedicated CI host")
        if self.dns:
            validate_zone(self.probe_zone)
        if "restored-agent" in steps and ("monitoring" in steps or self.monitoring or self.on_create != "standby"):
            raise ValueError("restore an agent in standby without enrollment")
        if self.install_only and ("gameap-daemon" not in steps or self.services or self.on_create != "standby"):
            raise ValueError("prepare the Daemon in standby without service bindings")
        for server in self.members:
            self.check_placement(server)

    @property
    def dns(self):
        return "dns-recursive" in self.components or "dns-authoritative" in self.components

    def configure(self, host: VerifiedHost):
        # Reuse the manual convergence path under the caller's lifecycle lock.
        from commands.provision import converge

        if converge(host.name, verified=host):
            raise OperationError("host configuration failed")

    def verify(self, host: VerifiedHost):
        if self.dns:
            probe_dns(host.address, self.probe_zone, recursive="dns-recursive" in self.components)

    def check_placement(self, server):
        steps = self.components
        for step in steps:
            if server.platform not in COMPONENTS[step].platforms:
                raise ValueError(f"{server.name}: {step} is not supported on {server.platform}")
        if "gameap-daemon" in steps and "svc_gameap_panel" in self.groups(server):
            raise ValueError("GameAP Panel and Daemon require separate hosts")
        if isinstance(server, Ubuntu):
            return
        if "monitoring" in steps and not self.monitoring:
            raise ValueError("agent enrollment requires a monitoring adapter")
        if "zabbix-server" in steps or "zabbix-recovery" in steps:
            if server.zone != "infra" or len(steps) != 2 or self.operations:
                raise ValueError("Zabbix requires a dedicated infrastructure VM")
            if self.services or self.monitoring or self.on_create != "standby":
                raise ValueError("restore Zabbix in standby without traffic or enrollment")
        if set(self.operation_groups) & {"svc_mysql", "mysql_router_clients", "svc_zabbix_mysql"}:
            self.check_database_placement(server)

    def check_database_placement(self, server):
        if (not isinstance(server, Guest) or server.zone != "infra" or server.cpu_model != "x86-64-v3"
                or server.template.release != 45 or self.on_create != "standby"
                or self.services or self.install_only):
            raise ValueError("MySQL requires Fedora 45 infrastructure VMs with x86-64-v3")
        groups = set(self.operation_groups)
        if "svc_mysql" in groups:
            if (set(self.components) - {"foundation", "restored-agent"}
                    or groups - {"svc_mysql", "svc_zabbix_mysql", "cloudflare_ssh_targets"}):
                raise ValueError("MySQL requires dedicated database VMs and separate clients")
        elif "svc_zabbix_mysql" in groups:
            raise ValueError("MySQL monitoring requires a database VM")

    def groups(self, server):
        groups = list(self.operation_groups)
        for step in self.components:
            group = COMPONENTS[step].group
            if step == "restored-agent" and isinstance(server, FedoraLXC):
                # The replacement operation only targets VMs in svc_zabbix_restored.
                group = "svc_zabbix_agent"
            if group:
                groups.append(group)
        return groups


def allocations(recipes):
    return [(server, recipe) for recipe in recipes for server in recipe.members]


def service_targets(recipes):
    targets = {}
    for server, recipe in allocations(recipes):
        if isinstance(server, Guest) and server.controller:
            continue
        for name in recipe.selectors:
            targets.setdefault(name, []).append(server.name)
    return targets
