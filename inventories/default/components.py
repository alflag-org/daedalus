"""Playbook, Ansible group and secret inputs for each configuration step."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Component:
    playbook: str
    group: str | None = None
    secrets: str = "none"
    platforms: tuple[str, ...] = ("vm", "lxc", "physical", "ubuntu")
    lxc_group: str | None = None

    def group_for(self, platform):
        return self.lxc_group if platform == "lxc" and self.lxc_group else self.group

    @property
    def path(self):
        return f"components/{self.playbook}.yml"


COMPONENTS = {
    "foundation": Component("foundation"),
    "applications": Component("services/applications", "app_hosts"),
    "yomiage": Component("services/yomiage", "svc_yomiage", "yomiage", platforms=("vm", "ubuntu")),
    "dns-recursive": Component("services/dns", "svc_dns_recursive"),
    "dns-authoritative": Component("services/dns", "svc_dns_authoritative"),
    "connector": Component("services/connector", "svc_connector", platforms=("lxc",)),
    "github-runner": Component("services/github-runner", "svc_github_runner", platforms=("lxc", "ubuntu")),
    "gameap-daemon": Component("services/gameap", "svc_gameap_daemon", platforms=("vm", "physical", "ubuntu")),
    # The replacement operation only targets VMs in svc_zabbix_restored.
    "restored-agent": Component("services/restored-agent", "svc_zabbix_restored", platforms=("vm", "lxc"),
                                lxc_group="svc_zabbix_agent"),
    "monitoring": Component("services/zabbix-agent", "svc_zabbix_agent", "zabbix-agent", platforms=("vm", "physical", "ubuntu")),
    "zabbix-server": Component("services/zabbix-server", "svc_zabbix_server", "zabbix-server", platforms=("vm", "ubuntu")),
    "zabbix-recovery": Component("services/zabbix-recovery", "svc_zabbix_recovery", platforms=("vm",)),
    "nginx": Component("nginx", "web_hosts", platforms=("ubuntu",)),
    "gameap-panel": Component("services/gameap", "svc_gameap_panel", "gameap-panel", platforms=("ubuntu",)),
}
