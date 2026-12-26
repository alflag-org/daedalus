"""Map Registry sources to reviewed Talos providers and their local networks."""

from dataclasses import dataclass, field, replace

from atlas_core import get_paths
from talos import BootDisk, ContainerTemplate, ManagedProvider, ProxmoxProvider, Template, image_name

from inventories.default.network import RESOLVERS
from scripts.container_images import build


@dataclass(frozen=True, kw_only=True)
class Cluster(ProxmoxProvider):
    bridge: str
    location: str
    tagged: bool = True
    zones: dict = field(default_factory=dict)
    resolvers: tuple[str, ...] = RESOLVERS
    boot_disks: dict[str, BootDisk] = field(default_factory=dict)
    container_generation: str | None = None
    container_node: str | None = None

    def container_template(self, release, generation=None):
        image, = (item for item in self.container_images if item.release == release
                  and (generation or self.container_generation) in (None, item.generation))
        return image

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
def fedora45(*, node, storage, import_storage, vmid, generation):
    return Template(
        name=FEDORA45 if generation is None else image_name(45, "vm", generation), release=45, build="1.4",
        sha256="50bdc5e70f6a24f540932d15411c1c6ae9fcfa40fb990d876d83c5cc823b2ad0",
        node=node, storage=storage, import_storage=import_storage, vmid=vmid,
    )


def fedora45_lxc(*, node, storage):
    return ContainerTemplate(
        node=node, storage=storage, release=45, generation="20261225211203",
        build="20261224_20:33",
        sha256="3c375908713300c92680cf701c32dab5c55bfe52bc37a1a5a01016bd84344e14",
        recipe_sha256="abaec11904c57c16cbce7adf6a745c84280a51d018449255c7ec058ef3cbdfa2",
        prepare=build, state_dir=get_paths().var / "container-images",
    )


NEW_CONTAINER = "20261226065513"
LXC45 = fedora45_lxc(node="kng01-pve01", storage="local")


PROVIDERS = provider_index(
    Cluster(
        alias="proxmox", cluster="kng01-pve", location="kng01", url="https://proxmox.access.internal:8006",
        tls_server_name="proxmox.alflag.org", bridge="vmbr0",
        boot_disks={"local-lvm": BootDisk(discard=True, ssd=True, iothread=True)},
        templates=(fedora45(node="kng01-pve01", storage="local-lvm", import_storage="local", vmid=9002, generation=None),),
        container_node="kng01-pve01",
        container_generation=LXC45.generation,
        container_images=(LXC45, replace(LXC45, generation=NEW_CONTAINER,
                                         recipe_sha256="ad97fe21a9e45adc1a3d354d464a7e038469bf68d7f8211c06736f06ca15b1ad")),
    ),
    Hardware(alias="physical", source_scope="kng01-pve", location="kng01", hosts=()),
)
