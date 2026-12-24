#!/usr/bin/python3
"""Archive closed UTC hours. An unavailable or conflicting NAS never authorizes removal."""

from datetime import UTC, datetime, timedelta
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import uuid

ROOT = Path("/var/log/central")
STATUS = Path("/var/lib/vector-archive")
HOUR = re.compile(r"(\d{4}/\d{2}/\d{2})/([a-z][a-z0-9-]*)/([01]\d|2[0-3])\.jsonl")


def publish(path, data):
    new = path.with_suffix(".tmp")
    new.write_text(json.dumps(data) + "\n")
    new.replace(path)


def fingerprint(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def snapshot(source, compressed):
    digest = hashlib.sha256()
    with source.open("rb") as reader, compressed.open("wb") as writer:
        with gzip.GzipFile(filename="", mode="wb", fileobj=writer, mtime=0) as stream:
            while chunk := reader.read(1024 * 1024):
                digest.update(chunk)
                stream.write(chunk)
    with compressed.open("rb") as stream:
        return digest.hexdigest(), hashlib.file_digest(stream, "sha256").hexdigest()


class Destination:
    def __init__(self):
        self.target = os.environ["ARCHIVE_TARGET"]
        self.root = os.environ["ARCHIVE_ROOT"]
        if (not re.fullmatch(r"[a-z_][a-z0-9_-]*@[a-z0-9][a-z0-9.-]*", self.target)
                or not re.fullmatch(r"(/[a-zA-Z0-9_-]+)+", self.root)):
            raise ValueError("invalid archive destination")
        self.ssh = [
            "ssh", "-F", "/dev/null", "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
            "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=15",
            "-o", "UserKnownHostsFile=/etc/vector/archive.known_hosts", "-o", "GlobalKnownHostsFile=/dev/null",
            "-i", os.path.join(os.environ["CREDENTIALS_DIRECTORY"], "archive.key"),
        ]

    def command(self, script):
        subprocess.run([*self.ssh, self.target, "set -eu; umask 077; " + script], check=True, timeout=90)

    def transfer(self, compressed, name, digest):
        directory = f"{self.root}/{name.parent}"
        temp = f".incoming-{uuid.uuid4().hex}"
        self.command(f"mkdir -p {directory}")
        subprocess.run(["rsync", "--timeout=90", "--chmod=F600", "-e", shlex.join(self.ssh),
                        str(compressed), f"{self.target}:{directory}/{temp}"], check=True, timeout=1800)
        # Hard links publish without replacing an object from a previous run.
        # A retry repairs a missing checksum only after rechecking the object.
        self.command(f"""
            cd {directory}
            trap 'rm -f {temp} {temp}.sha256' EXIT
            printf '%s  %s\n' {digest} {temp} | sha256sum -c - >/dev/null
            printf '%s  %s\n' {digest} {name.name} >{temp}.sha256
            test ! -L {name.name} && test ! -L {name.name}.sha256 || exit 1
            test -f {name.name} || ln {temp} {name.name}
            sha256sum -c {temp}.sha256 >/dev/null
            test -f {name.name}.sha256 || ln {temp}.sha256 {name.name}.sha256
            cmp {temp}.sha256 {name.name}.sha256
        """)


def archive(source, relative, state, destination, cutoff):
    record = state / relative.with_suffix(".json")
    record.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(record.read_text()) if record.exists() else {}
    info = source.stat()
    identity = fingerprint(info)
    if old.get("identity") == identity and info.st_mtime >= cutoff:
        return
    with tempfile.TemporaryDirectory(dir=state) as work:
        compressed = Path(work) / "hour.gz"
        raw_hash, digest = snapshot(source, compressed)
        if fingerprint(source.stat()) != identity:
            raise RuntimeError("hour changed during compression")
        if old.get("sha256") != raw_hash:
            # Preserve the first copy. A late write produces a new, complete
            # version, never an overwrite or a delta to concatenate.
            suffix = f".{raw_hash}.jsonl.gz" if old else ".jsonl.gz"
            name = relative.with_suffix(suffix)
            destination.transfer(compressed, name, digest)
            old = {"sha256": raw_hash, "gzip_sha256": digest, "object": str(name)}
        # Remember the exact snapshot that reached the NAS even if the source
        # changed in flight. The next run must choose a distinct version.
        publish(record, dict(old, identity=identity))
        if fingerprint(source.stat()) != identity:
            raise RuntimeError("hour changed during upload")
        if info.st_mtime < cutoff:
            # Check the remote object again before retiring the local copy.
            name = Path(old["object"])
            if (name.parent != relative.parent or name.name not in
                    (relative.name + ".gz", relative.stem + f".{raw_hash}.jsonl.gz")):
                raise ValueError("inconsistent archive metadata")
            if old["gzip_sha256"] != digest:
                raise ValueError("archive checksum changed")
            destination.command(f"cd {destination.root}/{name.parent}; "
                                f"printf '%s  %s\n' {digest} {name.name} | cmp - {name.name}.sha256; "
                                f"sha256sum -c {name.name}.sha256 >/dev/null")
            if fingerprint(source.stat()) == identity:
                source.unlink()


def main():
    days = int(os.environ["RETENTION_DAYS"])
    if days < 1 or not ROOT.is_mount():
        raise ValueError("missing log mount or invalid retention")
    destination = Destination()
    state = ROOT / ".archive"
    state.mkdir(mode=0o700, exist_ok=True)
    now = datetime.now(UTC)
    cutoff = (now - timedelta(days=days)).timestamp()
    closed = now.replace(minute=0, second=0, microsecond=0)
    oldest = STATUS / "oldest"
    for source in sorted(ROOT.glob("????/??/??/*/??.jsonl")):
        relative = source.relative_to(ROOT)
        match = HOUR.fullmatch(str(relative))
        if not match or not source.is_file() or source.resolve() != source:
            raise ValueError("unexpected archive source")
        hour = datetime.strptime(match[1] + match[3], "%Y/%m/%d%H").replace(tzinfo=UTC)
        if hour >= closed or source.stat().st_mtime > now.timestamp() - 300:
            continue
        record = state / relative.with_suffix(".json")
        if not record.exists() or json.loads(record.read_text())["identity"] != fingerprint(source.stat()):
            publish(oldest, int(hour.timestamp()))
            oldest.chmod(0o644)
        archive(source, relative, state, destination, cutoff)
    publish(oldest, 0)
    oldest.chmod(0o644)
    (STATUS / "success").touch()


if __name__ == "__main__":
    main()
