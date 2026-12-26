"""Bind the SSH host key obtained on the management path to one guest incarnation."""

from base64 import b64decode, b64encode
from hashlib import sha256
from ipaddress import IPv4Address
from pathlib import Path
import subprocess
import time

import talos
from atlas_core import get_paths

from scripts.global_registry import identifier, require


def key_file(build_id):
    return get_paths().var / "host-keys" / identifier(build_id)


def fingerprint(key):
    algorithm, data = talos.public_key(key).split()
    require(algorithm == "ssh-ed25519", "expected an Ed25519 host key")
    return "SHA256:" + b64encode(sha256(b64decode(data)).digest()).decode().rstrip("=")


def ssh_options(build_id):
    return ["-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
            "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "ControlPath=none", "-o", "ConnectTimeout=6",
            "-o", "UserKnownHostsFile=" + str(key_file(build_id)), "-o", "GlobalKnownHostsFile=/dev/null"]


def run_guest(row, script, *, timeout=60):
    args = ["ssh", "-F", "/dev/null", "-i", str(Path.home() / ".ssh/infra"),
            "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none", *ssh_options(row["id"]),
            "ops@" + str(IPv4Address(row["address"])), "sudo", "-n", "bash", "-se"]
    return subprocess.run(args, input=script, capture_output=True, text=True, timeout=timeout)


def pin(row):
    key = talos.public_key(row["ssh_public_key"])
    require(fingerprint(key) == row["ssh_fingerprint"], "management host key mismatch")
    path = key_file(row["id"])
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    address = str(IPv4Address(row["address"]))
    # Do not silently supersede the operator's independently verified key.
    existing = Path.home() / ".ssh/known_hosts"
    if existing.exists():
        lookup = subprocess.run(["ssh-keygen", "-F", address, "-f", str(existing)],
                                capture_output=True, text=True, timeout=10)
        require(lookup.returncode in (0, 1) and not lookup.stderr, "cannot inspect known host keys")
        matches = [line.split() for line in lookup.stdout.splitlines() if line and not line.startswith("#")]
        require(not matches or all(parts[1:3] == key.split() for parts in matches), "conflicting known host key")
    line = f"{address} {key}\n"
    if not path.exists():
        with path.open("x") as f:
            f.write(line)
    require(not path.is_symlink() and path.read_text() == line, "conflicting build key")


def remove_key(row):
    path = key_file(row["id"])
    if path.exists():
        require(not path.is_symlink() and path.read_text() == f"{row['address']} {row['ssh_public_key']}\n",
                "refusing to remove a different host key")
        path.unlink()


def establish_key(operation, api, host):
    row = operation.row
    if not row["ssh_fingerprint"]:
        if row["kind"] == "qemu":
            key = talos.cloud_init_host_key(api, host)
        else:
            key = talos.host_public_key(api, row["node"], row["kind"], row["vmid"])
        operation.update("CONFIGURING", ssh_fingerprint=fingerprint(key), ssh_public_key=key)
    row = operation.row
    pin(row)
    script = "test -x /usr/bin/python3\n"
    if row["kind"] == "lxc":
        script += "test -f /var/lib/talos-ssh-ready\ntouch /var/lib/talos-ssh-enrolled\n"
    deadline = time.monotonic() + 300
    while True:
        try:
            if run_guest(row, script, timeout=15).returncode == 0:
                return
        except subprocess.TimeoutExpired:
            pass
        if time.monotonic() >= deadline:
            raise talos.OperationError("pinned SSH, Python or passwordless sudo unavailable")
        time.sleep(3)
