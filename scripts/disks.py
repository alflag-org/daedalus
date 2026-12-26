"""Match guest-side mounts to Talos disk evidence without adopting foreign media."""

from pathlib import Path
import shlex
from uuid import uuid4

from inventories.default.machines import Guest
from scripts.bootstrap import run_guest
from scripts.global_registry import require

MOUNT = Path(__file__).resolve().parents[1] / "roles/guest_storage/files/data-volume.sh"


def evidence(server, host):
    vm = isinstance(server, Guest)
    devices = {"scsi0" if vm else "rootfs": None}
    devices.update({f"scsi{i}": d for i, d in enumerate(server.disks, 1)} if vm else
                   {f"mp{i}": m for i, m in enumerate(server.mounts)})
    volumes = dict(host.volumes)
    require(devices.keys() == volumes.keys() and len(set(volumes.values())) == len(devices), "disk set differs")
    rows = []
    for slot, disk in devices.items():
        entry = dict(slot=slot, volume=volumes[slot], retain=bool(disk and disk.retain))
        if vm and disk:
            entry["serial"] = disk.serial
        rows.append(entry)
    return rows


def prepare(operation, host, *, readonly=False):
    server = operation.server
    expected = evidence(server, host)
    if not operation.row["disks"]:
        require(not readonly, "missing disk evidence")
        operation.update("CONFIGURING", disks=expected)
    by_slot = {d["slot"]: d for d in operation.row["disks"]}
    require(all(all(by_slot[d["slot"]].get(k) == v for k, v in d.items()) for d in expected),
            "disk ownership changed")
    if not isinstance(server, Guest):
        for mount in server.mounts:
            command = shlex.join(["mountpoint", "-q", mount.path])
            require(run_guest(operation.row, command).returncode == 0, "container data mount unavailable")
        return
    for index, disk in enumerate(server.disks, 1):
        entry = by_slot[f"scsi{index}"]
        mode = "verify" if readonly else "mount"
        if not entry.get("uuid"):
            require(not readonly and not disk.uuid, "missing filesystem evidence")
            # Persist the intended UUID first. If creation was interrupted, only
            # resume an already matching filesystem, never retry formatting.
            entry = dict(entry, uuid=str(uuid4()))
            by_slot[entry["slot"]] = entry
            operation.update("CONFIGURING", disks=list(by_slot.values()))
            mode = "initialize"
        args = shlex.join([disk.serial, str(disk.size_gib * 1024**3), disk.path, entry["uuid"], mode])
        script = f"set -- {args}\n" + MOUNT.read_text()
        require(run_guest(operation.row, script, timeout=300).returncode == 0,
                f"data volume {entry['slot']} not verified, inspect before resuming")
