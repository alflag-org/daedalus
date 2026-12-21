"""Prepare an SSH-capable Fedora container archive from a verified LXC rootfs."""

import gzip
import hashlib
import lzma
from pathlib import Path
import shutil
import sys
from tarfile import SYMTYPE, TarInfo

# Linux Containers signed SHA256SUMS for fedora/45/amd64/default/20261218_20:33.
ROOTFS_SHA256 = "66a03af8fdc15f3b21919b988fab8660a1ae0cd1f2de785b6943b74038e22d8a"

UNIT = b"""[Unit]
Description=Prepare key-only access to the new container
Wants=network-online.target
After=network-online.target
ConditionPathExists=!/var/lib/talos-ssh-ready

[Service]
Type=oneshot
TimeoutStartSec=15min
ExecStart=/usr/bin/bash /usr/local/sbin/talos-first-boot

[Install]
WantedBy=multi-user.target
"""

BOOTSTRAP = b"""set -euo pipefail
test -s /root/.ssh/authorized_keys
if ! id ops >/dev/null 2>&1; then
    useradd --create-home --user-group --groups wheel --shell /bin/bash ops
fi
install -d -m 0700 -o ops -g ops /home/ops/.ssh
install -m 0600 -o ops -g ops /root/.ssh/authorized_keys /home/ops/.ssh/authorized_keys
echo 'ops ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-ops
chmod 0440 /etc/sudoers.d/90-ops
visudo -cf /etc/sudoers.d/90-ops
install -d -m 0755 /etc/ssh/sshd_config.d
printf '%s\\n' 'PermitRootLogin no' 'PasswordAuthentication no' 'KbdInteractiveAuthentication no' > /etc/ssh/sshd_config.d/01-bootstrap.conf
dnf5 -y --setopt=install_weak_deps=False install openssh-server python3
ssh-keygen -A
sshd -t
systemctl enable --now sshd
touch /var/lib/talos-ssh-ready
systemctl disable talos-first-boot.service
"""


def prepare(source, destination):
    with source.open("rb") as base:
        if hashlib.file_digest(base, "sha256").hexdigest() != ROOTFS_SHA256:
            raise ValueError("unexpected Fedora root filesystem")
        base.seek(0)
        # Prepend the bootstrap files without unpacking privileged rootfs metadata.
        with destination.open("xb") as output, gzip.GzipFile(
            filename="", mode="wb", fileobj=output, mtime=0, compresslevel=2
        ) as archive:
            for path, data, mode in (
                ("usr/local/sbin/talos-first-boot", BOOTSTRAP, 0o755),
                ("etc/systemd/system/talos-first-boot.service", UNIT, 0o644),
                # Fedora runs preset-all after the archive is unpacked.
                ("etc/systemd/system-preset/00-daedalus.preset", b"enable talos-first-boot.service\n", 0o644),
            ):
                entry = TarInfo("./" + path)
                entry.mode = mode
                entry.size = len(data)
                archive.write(entry.tobuf())
                archive.write(data + bytes(-entry.size % 512))
            link = TarInfo("./etc/systemd/system/multi-user.target.wants/talos-first-boot.service")
            link.type = SYMTYPE
            link.linkname = "../talos-first-boot.service"
            archive.write(link.tobuf())
            with lzma.open(base) as rootfs:
                shutil.copyfileobj(rootfs, archive)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]), Path(sys.argv[2]))
