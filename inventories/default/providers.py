"""Map Registry sources to reviewed Talos providers and their local networks."""

from dataclasses import dataclass, field

from talos import BootDisk, ManagedProvider, ProxmoxProvider, Template

from inventories.default.network import RESOLVERS


@dataclass(frozen=True, kw_only=True)
class Cluster(ProxmoxProvider):
    bridge: str
    location: str
    tagged: bool = True
    zones: dict = field(default_factory=dict)
    resolvers: tuple[str, ...] = RESOLVERS
    boot_disks: dict[str, BootDisk] = field(default_factory=dict)

    def image(self, name):
        for template in self.templates:
            if template.name == name:
                return template
        raise ValueError(f"{self.alias}: missing image placement for {name}")


@dataclass(frozen=True, kw_only=True)
class Hardware(ManagedProvider):
    source_scope: str
    location: str
    zones: dict = field(default_factory=dict)
    resolvers: tuple[str, ...] = RESOLVERS


def provider_index(*providers):
    result = {}
    for provider in providers:
        key = ("proxmox", provider.cluster) if isinstance(provider, Cluster) else ("smbios", provider.source_scope)
        if key in result:
            raise ValueError("ambiguous Registry source scope")
        result[key] = provider
    return result


FEDORA45 = "fedora-45-1-4"


# SHA-256 from the signed Fedora Cloud x86_64 CHECKSUM.
def fedora45(*, node, storage, import_storage, vmid):
    return Template(
        name=FEDORA45, release=45, build="1.4",
        sha256="50bdc5e70f6a24f540932d15411c1c6ae9fcfa40fb990d876d83c5cc823b2ad0",
        node=node, storage=storage, import_storage=import_storage, vmid=vmid,
    )


PROVIDERS = provider_index(
    Cluster(
        alias="proxmox", cluster="kng01-pve", location="kng01", url="https://proxmox.access.internal:8006",
        tls_server_name="proxmox.alflag.org", bridge="vmbr0",
        boot_disks={"local-lvm": BootDisk(discard=True, ssd=True, iothread=True)},
        templates=(fedora45(node="kng01-pve01", storage="local-lvm", import_storage="local", vmid=9002),),
    ),
    Hardware(alias="physical", source_scope="kng01-pve", location="kng01", hosts=()),
)
