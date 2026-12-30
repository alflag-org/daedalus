"""Ansible roles, playbooks and secret inputs for recipe steps."""

from dataclasses import dataclass
from itertools import groupby


@dataclass(frozen=True)
class Component:
    playbook: str
    group: str | None = None
    secrets: str = "none"
    platforms: tuple[str, ...] = ("vm", "lxc", "physical", "ubuntu")
    lxc_group: str | None = None
    role: str | None = None

    def group_for(self, platform):
        return self.lxc_group if platform == "lxc" and self.lxc_group else self.group

    @property
    def path(self):
        return f"components/{self.playbook}.yml"


COMPONENTS = {
    "os-base": Component("host", role="foundation/os_base"),
    "automatic-updates": Component("host", role="foundation/automatic_updates"),
    "vm-swap": Component("host", role="foundation/vm_swap", platforms=("ubuntu",)),
    "qemu-guest-agent": Component("host", role="foundation/qemu_guest_agent", platforms=("vm", "ubuntu")),
    "operator": Component("host", role="foundation/operator"),
    "atlas-host": Component("host", role="atlas_host"),
    "ssh-server": Component("host", role="ssh_server"),
    "systemd-resolved": Component("host", role="systemd_resolved"),
    "vector-agent": Component("services/vector-agent", "svc_vector_agent"),
    "vector-aggregator": Component("services/vector-aggregator", "svc_vector_aggregator", platforms=("vm", "lxc")),
    "build-agent": Component("services/build-agent", "svc_zabbix_agent", platforms=("vm", "lxc")),
    "collector-monitoring": Component("services/collector-monitoring", "svc_zabbix_agent", platforms=("vm", "lxc")),
    "applications": Component("services/applications", "app_hosts"),
    "dokuwiki": Component("services/dokuwiki", "svc_dokuwiki", platforms=("lxc",)),
    "yomiage": Component("services/yomiage", "svc_yomiage", "yomiage", platforms=("vm", "ubuntu")),
    "dns-recursive": Component("services/dns", "svc_dns_recursive"),
    "dns-authoritative": Component("services/dns", "svc_dns_authoritative"),
    "connector": Component("services/connector", "svc_connector", platforms=("lxc",)),
    "github-runner": Component("services/github-runner", "svc_github_runner", platforms=("lxc", "ubuntu")),
    "gameap-daemon": Component("services/gameap", "svc_gameap_daemon", platforms=("vm", "physical", "ubuntu")),
    "valkey": Component("services/valkey", "svc_valkey", platforms=("vm",)),
    # The replacement operation only targets VMs in svc_zabbix_restored.
    "restored-agent": Component("services/restored-agent", "svc_zabbix_restored", platforms=("vm", "lxc"),
                                lxc_group="svc_zabbix_agent"),
    "monitoring": Component("services/zabbix-agent", "svc_zabbix_agent", "zabbix-agent", platforms=("vm", "physical", "ubuntu")),
    "zabbix-server": Component("services/zabbix-server", "svc_zabbix_server", "zabbix-server", platforms=("vm", "lxc", "ubuntu")),
    "zabbix-recovery": Component("services/zabbix-recovery", "svc_zabbix_recovery", platforms=("vm", "lxc")),
    "nginx": Component("nginx", "web_hosts", platforms=("ubuntu",)),
    "gameap-panel": Component("services/gameap", "svc_gameap_panel", "gameap-panel", platforms=("vm", "ubuntu")),
}


def batches(steps):
    """Only consecutive host roles without secret inputs share an Ansible process."""
    def shared(name):
        step = COMPONENTS[name]
        return step.role is not None and step.secrets == "none"

    for combine, names in groupby(steps, key=shared):
        if combine:
            yield tuple(names)
        else:
            for name in names:
                yield (name,)
