"""Application settings must match the host's declared application assignments."""

from .base import Assignment


YOMIAGE = Assignment("app", ("yomiage", "applications"))


def check_variables(recipe, host):
    if bool(host.get("application_services")) != ("applications" in recipe.components):
        raise ValueError("application_services must match the applications component")
