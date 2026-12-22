"""Service contributions to host configuration and explicit playbooks."""

from collections.abc import Callable
from dataclasses import dataclass

from talos import VerifiedHost


@dataclass(frozen=True)
class Service:
    """A CLI name selects the service. Only components participate in apply."""

    name: str | None = None
    components: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    # A co-located service cannot turn off another service's safety flag.
    host_flags: tuple[str, ...] = ()
    verify: Callable[[VerifiedHost], None] | None = None
