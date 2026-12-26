"""Prepare an SSH-capable Fedora container archive from a verified LXC rootfs."""

import gzip
import hashlib
import lzma
import shutil
from tarfile import SYMTYPE, TarInfo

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


ANNOUNCE = b"""[Unit]
Description=Present this container's public host key to the management console
After=talos-first-boot.service
ConditionPathExists=!/var/lib/talos-ssh-enrolled

[Service]
ExecStart=/usr/bin/bash /usr/local/sbin/talos-announce-key
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
"""

PUBLIC_KEY = b"""set -euo pipefail
test -f /var/lib/talos-ssh-ready
read -r kind encoded _ < /etc/ssh/ssh_host_ed25519_key.pub
while ! test -e /var/lib/talos-ssh-enrolled; do
    for console in /dev/tty1 /dev/console; do
        if test -c "$console"; then
            printf '\\nTALOS-HOST-KEY %s %s\\n' "$kind" "$encoded" > "$console" || :
        fi
    done
    sleep 3
done
"""


def prepare(source, destination, sha256):
    with source.open("rb") as base:
        if hashlib.file_digest(base, "sha256").hexdigest() != sha256:
            raise ValueError("unexpected Fedora root filesystem")
        base.seek(0)
        # Prepend the bootstrap files without unpacking privileged rootfs metadata.
        with destination.open("xb") as output, gzip.GzipFile(
            filename="", mode="wb", fileobj=output, mtime=0, compresslevel=2
        ) as archive:
            for path, data, mode in (
                ("usr/local/sbin/talos-first-boot", BOOTSTRAP, 0o755),
                ("usr/local/sbin/talos-announce-key", PUBLIC_KEY, 0o755),
                ("etc/systemd/system/talos-announce-key.service", ANNOUNCE, 0o644),
                ("etc/systemd/system/talos-first-boot.service", UNIT, 0o644),
                # Fedora runs preset-all after the archive is unpacked.
                ("etc/systemd/system-preset/00-daedalus.preset", b"enable talos-first-boot.service\nenable talos-announce-key.service\n", 0o644),
            ):
                entry = TarInfo("./" + path)
                entry.mode = mode
                entry.size = len(data)
                archive.write(entry.tobuf())
                archive.write(data + bytes(-entry.size % 512))
            for name in ("talos-first-boot", "talos-announce-key"):
                link = TarInfo(f"./etc/systemd/system/multi-user.target.wants/{name}.service")
                link.type = SYMTYPE
                link.linkname = f"../{name}.service"
                archive.write(link.tobuf())
            with lzma.open(base) as rootfs:
                shutil.copyfileobj(rootfs, archive)
