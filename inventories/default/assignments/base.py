"""Host configuration and membership in explicit playbooks."""

from collections.abc import Callable
from dataclasses import dataclass

from talos import VerifiedHost


@dataclass(frozen=True)
class Assignment:
    """Named items participate in --service selection. Unnamed items apply host-wide."""

    name: str | None = None
    components: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    # A co-located service cannot turn off another service's safety flag.
    host_flags: tuple[str, ...] = ()
    verify: Callable[[VerifiedHost], None] | None = None
