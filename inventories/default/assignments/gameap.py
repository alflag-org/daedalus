"""Keep GameAP Panel and Daemon on separate hosts."""

from .base import Assignment


GAMEAP_PANEL = Assignment("gameap-panel", ("gameap-panel",))
GAMEAP_DAEMON = Assignment("gameap-daemon", ("gameap-daemon",))


def check_placement(recipe, server):
    if "gameap-daemon" not in recipe.components:
        return
    if "svc_gameap_panel" in recipe.groups(server):
        raise ValueError("GameAP Panel and Daemon require separate hosts")
    if server.platform == "lxc":
        if server.name != "game-node01" or len(server.mounts) != 1:
            raise ValueError("no retained game volume for this container")
        mount, = server.mounts
        if (not mount.retain or mount.path != "/srv/gameap"
                or mount.volume_id != f"{mount.storage}:vm-{server.vmid}-disk-1"):
            raise ValueError("game volume does not belong to this container")
