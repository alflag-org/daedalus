"""Keep GameAP Panel and Daemon on separate hosts."""

from .base import Assignment


GAMEAP_PANEL = Assignment("gameap-panel", ("gameap-panel",))
GAMEAP_DAEMON = Assignment("gameap-daemon", ("gameap-daemon",))


def check_placement(recipe, server):
    if "gameap-daemon" in recipe.components and "svc_gameap_panel" in recipe.groups(server):
        raise ValueError("GameAP Panel and Daemon require separate hosts")
