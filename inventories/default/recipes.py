"""The site supplies configuration and acceptance checks. Talos owns power and traffic."""

from dataclasses import dataclass

from talos import OperationError, Recipe, VerifiedHost

from scripts.dns_probe import probe_dns, validate_zone


@dataclass(frozen=True, kw_only=True)
class StandardRecipe(Recipe):
    install_only: bool = False

    def configure(self, host: VerifiedHost):
        # Reuse the manual convergence path under the caller's lifecycle lock.
        from commands.provision import converge

        if converge(host.name, verified=host):
            raise OperationError("host configuration failed")


@dataclass(frozen=True, kw_only=True)
class DNSRecipe(StandardRecipe):
    recursive: bool
    zone: str = "srv.alflag.internal."

    def __post_init__(self):
        validate_zone(self.zone)

    def verify(self, host: VerifiedHost):
        probe_dns(host.address, self.zone, recursive=self.recursive)
