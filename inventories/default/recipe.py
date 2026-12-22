"""Resolve the ordered configuration and explicit operation targets for each member."""

from collections.abc import Callable
from dataclasses import dataclass, field

from talos import HAProxyBinding, OperationError, Recipe as TalosRecipe, Route, VerifiedHost

from inventories.default import services
from inventories.default.components import COMPONENTS
from inventories.default.lifecycles import BASE, Lifecycle
from inventories.default.machines import Guest, Server
from inventories.default.placements import Placement
from inventories.default.services import Service


@dataclass(frozen=True, kw_only=True)
class Recipe(TalosRecipe):
    machine: Callable[[Placement], Server]
    lifecycle: Lifecycle = BASE
    services: tuple[Service, ...] = ()
    routes: dict[str, Route | HAProxyBinding] = field(default_factory=dict)

    @property
    def selectors(self):
        return [service.name for service in self.services if service.name is not None]

    def components_for(self, name=None):
        if name is not None and name not in self.selectors:
            raise ValueError(f"service not assigned: {name}")
        selected = (service for service in self.services if name is None or service.name == name)
        return self.lifecycle.components(selected)

    @property
    def components(self):
        return self.components_for()

    @property
    def extra_groups(self):
        return tuple(dict.fromkeys(group for service in self.services for group in service.groups))

    @property
    def host_flags(self):
        return {flag for service in self.services for flag in service.host_flags}

    def __post_init__(self):
        if len(set(self.selectors)) != len(self.selectors):
            raise ValueError("duplicate service assignment")
        if not set(self.extra_groups) <= services.EXTRA_GROUPS:
            raise ValueError("assign routine services through the recipe")
        steps = self.components
        if not steps or steps[0] != "foundation" or len(steps) != len(set(steps)):
            raise ValueError("start with foundation and run each component once")
        unknown = set(steps) - COMPONENTS.keys()
        if unknown:
            raise ValueError(f"unknown components: {sorted(unknown)}")
        services.check_assignment(self)

    def configure(self, host: VerifiedHost):
        # Reuse the manual convergence path under the caller's lifecycle lock.
        from commands.provision import converge

        if converge(host.name, verified=host):
            raise OperationError("host configuration failed")

    def verify(self, host: VerifiedHost):
        for service in self.services:
            if service.verify:
                service.verify(host)

    def check_placement(self, server):
        for step in self.components:
            if server.platform not in COMPONENTS[step].platforms:
                raise ValueError(f"{server.name}: {step} is not supported on {server.platform}")
        services.check_placement(self, server)

    def groups(self, server):
        groups = list(self.extra_groups)
        for step in self.components:
            group = COMPONENTS[step].group_for(server.platform)
            if group and group not in groups:
                groups.append(group)
        return groups


def service_targets(members):
    targets = {}
    for server, recipe in members:
        if isinstance(server, Guest) and server.controller:
            continue
        for name in recipe.selectors:
            targets.setdefault(name, []).append(server.name)
    return targets
