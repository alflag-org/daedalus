"""One apply sequence per host, shared by manual convergence and Talos create."""

from dataclasses import dataclass

from talos import Lifecycle as HostLifecycle


@dataclass(frozen=True, kw_only=True)
class Lifecycle(HostLifecycle):
    apply: tuple[str, ...] = ("foundation", "services")

    def __post_init__(self):
        super().__post_init__()
        if self.apply.count("services") != 1:
            raise ValueError("expand the selected services once per host")

    def components(self, services):
        selected = tuple(component for service in services for component in service.components)
        index = self.apply.index("services")
        return self.apply[:index] + selected + self.apply[index + 1:]


STANDARD = Lifecycle(apply=("foundation", "services", "restored-agent"))
ENROLLED = Lifecycle(apply=("foundation", "services", "monitoring"))
BASE = Lifecycle()
