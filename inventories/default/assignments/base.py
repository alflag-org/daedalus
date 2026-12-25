"""Host configuration and membership in explicit playbooks."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from talos import VerifiedHost

if TYPE_CHECKING:
    from inventories.default.machines import FedoraLXC, Guest
    from inventories.default.recipe import Recipe


@dataclass(frozen=True)
class Assignment:
    """Named items participate in --service selection. Unnamed items apply host-wide."""

    name: str | None = None
    components: tuple[str, ...] = ()
    groups: tuple[str, ...] = ()
    # A co-located service cannot turn off another service's safety flag.
    host_flags: tuple[str, ...] = ()
    after_configure: Callable[[VerifiedHost], None] | None = None
    before_release: Callable[["Recipe", "Guest | FedoraLXC"], None] | None = None
    verify: Callable[[VerifiedHost], None] | None = None
