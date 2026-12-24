"""Keep private CI isolated even during a single-service run."""

from .base import Assignment


GITHUB_RUNNER = Assignment("github-runner", ("github-runner",))


def check_assignment(recipe):
    steps = recipe.service_components
    if "github-runner" in steps and (
        steps - {"github-runner", "restored-agent", "monitoring", "vector-agent"}
        or set(recipe.extra_groups) - {"cloudflare_ssh_targets"}
    ):
        raise ValueError("GitHub Runner requires a dedicated CI host")
