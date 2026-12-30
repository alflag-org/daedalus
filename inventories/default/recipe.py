"""Resolve the ordered configuration and explicit operation targets for each member."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import partial

from talos import HAProxyBinding, OperationError, Recipe as TalosRecipe, Route, VerifiedHost

from inventories.default import assignments
from inventories.default.assignments import Assignment
from inventories.default.components import COMPONENTS
from inventories.default.machines import Guest, Server, Ubuntu
from inventories.default.naming import DEFAULT_TEMPLATE, check_template
from inventories.default.placements import Placement, container
from inventories.default.providers import NEW_CONTAINER, Cluster, Hardware


@dataclass(frozen=True, kw_only=True)
class Recipe(TalosRecipe):
    machine: Callable[[Placement, Cluster | Hardware], Server]
    assignments: tuple[Assignment, ...]
    name_template: str = DEFAULT_TEMPLATE
    serial_scope: str = "global"
    operation: object | None = field(default=None, compare=False, repr=False)
    routes: dict[str, Route | HAProxyBinding] = field(default_factory=dict)

    def for_container(self, *, cores, memory_mib, disk_gib, mounts=()):
        return replace(
            self,
            machine=partial(container, cores=cores, memory_mib=memory_mib, disk_gib=disk_gib,
                            mounts=mounts, generation=NEW_CONTAINER),
            assignments=tuple(a for a in self.assignments if a is not assignments.QEMU_GUEST_AGENT),
        )

    @property
    def selectors(self):
        return [item.name for item in self.assignments if item.name is not None]

    def components_for(self, name=None):
        if name is not None and name not in self.selectors:
            raise ValueError(f"service not assigned: {name}")
        selected = (item for item in self.assignments if name is None or item.name in (None, name))
        return tuple(step for item in selected for step in item.components)

    @property
    def components(self):
        return self.components_for()

    @property
    def host_roles(self):
        return {name: COMPONENTS[name].role for name in self.components if COMPONENTS[name].role}

    @property
    def service_components(self):
        return {name for name in self.components if COMPONENTS[name].role is None}

    @property
    def extra_groups(self):
        return tuple(dict.fromkeys(group for item in self.assignments for group in item.groups))

    def __post_init__(self):
        check_template(self.name_template, self.serial_scope)
        if len(set(self.selectors)) != len(self.selectors):
            raise ValueError("duplicate service assignment")
        if not set(self.extra_groups) <= assignments.EXTRA_GROUPS:
            raise ValueError("select the component that owns this group")
        steps = self.components
        if len(steps) != len(set(steps)):
            raise ValueError("run each component once")
        unknown = set(steps) - COMPONENTS.keys()
        if unknown:
            raise ValueError(f"unknown components: {sorted(unknown)}")
        assignments.check_assignment(self)

    def configure(self, host: VerifiedHost):
        # Reuse the manual convergence path under the caller's lifecycle lock.
        from commands.provision import converge

        if self.operation:
            self.operation.configuring(host)
        if converge(host.name, verified=host):
            raise OperationError("host configuration failed")
        for item in self.assignments:
            if item.after_configure:
                item.after_configure(host)

    def verify(self, host: VerifiedHost):
        if self.operation:
            self.operation.verifying(host)
        for item in self.assignments:
            if item.verify:
                item.verify(host)
        if self.operation:
            from scripts.acceptance import verify
            verify(host, self, readonly=self.operation.readonly)

    def check_placement(self, server):
        if isinstance(server, Ubuntu) and server.lxc and {"vm-swap", "qemu-guest-agent"}.intersection(self.components):
            raise ValueError(f"{server.name}: VM roles require a virtual machine")
        for step in self.components:
            if server.platform not in COMPONENTS[step].platforms:
                raise ValueError(f"{server.name}: {step} is not supported on {server.platform}")
        assignments.check_placement(self, server)

    def groups(self, server):
        groups = list(self.extra_groups)
        for step in self.components:
            group = COMPONENTS[step].group_for(server.platform)
            if group and group not in groups:
                groups.append(group)
        return groups


def assignment_targets(members):
    targets = {}
    for server, recipe in members:
        if isinstance(server, Guest) and server.controller:
            continue
        for name in recipe.selectors:
            targets.setdefault(name, []).append(server.name)
    return targets
