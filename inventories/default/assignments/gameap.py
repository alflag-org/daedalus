"""Separate GameAP Panel, Daemon preparation and enrollment."""

from .base import Assignment


INSTALL_ONLY = "services_gameap_daemon_install_only"

GAMEAP_PANEL = Assignment("gameap-panel", ("gameap-panel",))
GAMEAP_DAEMON = Assignment("gameap-daemon", ("gameap-daemon",))
GAMEAP_DAEMON_INSTALL_ONLY = Assignment("gameap-daemon", ("gameap-daemon",), host_flags=(INSTALL_ONLY,))


def install_only(recipe):
    return INSTALL_ONLY in recipe.host_flags


def check_assignment(recipe):
    if install_only(recipe) and (
        "gameap-daemon" not in recipe.components or recipe.routes or recipe.on_create != "standby"
    ):
        raise ValueError("prepare the Daemon in standby without service bindings")


def check_placement(recipe, server):
    if "gameap-daemon" in recipe.components and "svc_gameap_panel" in recipe.groups(server):
        raise ValueError("GameAP Panel and Daemon require separate hosts")


def check_variables(recipe, host):
    if host.get(INSTALL_ONLY, False) is not install_only(recipe):
        raise ValueError("conflicting GameAP installation policy")
