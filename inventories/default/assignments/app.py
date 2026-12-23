"""Application settings must match the host's declared application assignments."""


def check_variables(recipe, host):
    if bool(host.get("application_services")) != ("applications" in recipe.components):
        raise ValueError("application_services must match the applications component")
