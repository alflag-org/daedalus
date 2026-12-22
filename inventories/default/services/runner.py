"""Keep private CI isolated even during a single-service run."""

from .base import Service


GITHUB_RUNNER = Service("github-runner", ("github-runner",))


def check_assignment(recipe):
    steps = set(recipe.components)
    if "github-runner" in steps and (
        steps - {"foundation", "github-runner", "restored-agent", "monitoring"}
        or set(recipe.extra_groups) - {"cloudflare_ssh_targets"}
    ):
        raise ValueError("GitHub Runner requires a dedicated CI host")
