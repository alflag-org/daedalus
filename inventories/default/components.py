"""Host configuration shared by Talos, Ansible inventory and provision."""

from dataclasses import dataclass, field

from talos import HAProxyBinding, OperationError, Recipe as TalosRecipe, Route, VerifiedHost

from scripts.dns_probe import probe_dns, validate_zone


@dataclass(frozen=True)
class Component:
    playbook: str
    group: str | None = None
    secrets: str = "none"
    platforms: tuple[str, ...] = ("vm", "lxc", "physical", "ubuntu")


COMPONENTS = {
    "foundation": Component("foundation"),
    "applications": Component("services/applications", "app_hosts"),
    "yomiage": Component("services/yomiage", "svc_yomiage", "yomiage", platforms=("vm", "ubuntu")),
    "dns-recursive": Component("services/dns", "svc_dns_recursive"),
    "dns-authoritative": Component("services/dns", "svc_dns_authoritative"),
    "connector": Component("services/connector", "svc_connector", platforms=("lxc",)),
    "github-runner": Component("services/github-runner", "svc_github_runner", platforms=("lxc", "ubuntu")),
    "gameap-daemon": Component("services/gameap", "svc_gameap_daemon", platforms=("vm", "physical", "ubuntu")),
    "restored-agent": Component("services/restored-agent", "svc_zabbix_restored", platforms=("vm", "lxc")),
    "monitoring": Component("services/zabbix-agent", "svc_zabbix_agent", "zabbix-agent", platforms=("vm", "physical", "ubuntu")),
    "zabbix-server": Component("services/zabbix-server", "svc_zabbix_server", "zabbix-server", platforms=("vm", "ubuntu")),
    "zabbix-recovery": Component("services/zabbix-recovery", "svc_zabbix_recovery", platforms=("vm",)),
    "nginx": Component("nginx", "web_hosts", platforms=("ubuntu",)),
    "gameap-panel": Component("services/gameap", "svc_gameap_panel", "gameap-panel", platforms=("ubuntu",)),
}


@dataclass(frozen=True, kw_only=True)
class Recipe(TalosRecipe):
    components: tuple[str, ...]
    services: dict[str, Route | HAProxyBinding] = field(default_factory=dict)
    install_only: bool = False
    probe_zone: str = "srv.alflag.internal."

    def __post_init__(self):
        steps = self.components
        if not steps or steps[0] != "foundation" or len(steps) != len(set(steps)):
            raise ValueError("start with foundation and run each component once")
        unknown = set(steps) - COMPONENTS.keys()
        if unknown:
            raise ValueError(f"unknown components: {sorted(unknown)}")
        if "dns-recursive" in steps and "dns-authoritative" in steps:
            raise ValueError("choose one DNS role")
        if self.dns:
            validate_zone(self.probe_zone)
        if "restored-agent" in steps and ("monitoring" in steps or self.monitoring or self.on_create != "standby"):
            raise ValueError("restore an agent in standby without enrollment")
        if self.install_only and ("gameap-daemon" not in steps or self.services or self.on_create != "standby"):
            raise ValueError("prepare the Daemon in standby without service bindings")

    @property
    def dns(self):
        return "dns-recursive" in self.components or "dns-authoritative" in self.components

    def configure(self, host: VerifiedHost):
        # Reuse the manual convergence path under the caller's lifecycle lock.
        from commands.provision import converge

        if converge(host.name, verified=host):
            raise OperationError("host configuration failed")

    def verify(self, host: VerifiedHost):
        if self.dns:
            probe_dns(host.address, self.probe_zone, recursive="dns-recursive" in self.components)
