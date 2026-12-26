"""Build ownership, admission, and replay boundaries."""

from base64 import b64encode
from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from talos import ConfigurationError, OperationError, VerifiedHost

from inventories.default.builds import Policy
from inventories.default.hosts import host_entry
from inventories.default.placements import Placement
from inventories.default.providers import PROVIDERS
from inventories.default.recipes import RECIPES, build_recipe
from scripts import bootstrap, builds, disks
from scripts.infrastructure import infrastructure


def host_key(char):
    return "ssh-ed25519 " + b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + char * 32).decode()


class BuildTests(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.provider = replace(PROVIDERS["proxmox", "kng01-pve"],
                                zones={"infra": dict(cidr="192.0.2.0/24", gateway="192.0.2.1", vlan_id=123)})
        self.key = self.home / "operator.pub"
        self.key.write_text(host_key(b"x"))

    def test_fixed_name_requires_its_own_family_pool(self):
        recipe = replace(RECIPES["check-lxc"], name_template="fixed")
        with self.assertRaisesRegex(ConfigurationError, "address pool"):
            builds.proposal(None, "fixed", Policy("lxc"), recipe, "fixed")

    def test_both_drivers_use_the_same_reserved_machine_on_resume(self):
        for key, kind, name in (("check-vm", "qemu", "app100"), ("check-lxc", "lxc", "ci-west"),
                                ("log", "qemu", "vector"), ("log", "qemu", "central-storage-west-100")):
            with self.subTest(family=key, name=name):
                provider = self.provider
                planned = Placement(key + "01", "192.0.2.12", 111, kind, "02:01:02:03:04:05",
                                    scope=provider.cluster, build={"disks": []})
                recipe = build_recipe(RECIPES[key])
                base = recipe.machine(planned, provider)
                actual = replace(planned, name=name)
                uid = str(uuid4()) if kind == "qemu" else "lxc:" + planned.mac
                root = "local-lvm:vm-111-disk-0"
                volumes = [("rootfs" if kind == "lxc" else "scsi0", root)]
                if key == "log":
                    volumes.append(("scsi1", "hdd-01:111/vm-111-disk-0.raw"))
                slot = builds.slot_for(base)
                host = VerifiedHost(actual.name, actual.address, uid if kind == "qemu" else None, slot,
                                    actual.mac if kind == "lxc" else None, tuple(volumes))
                row = dict(family=key, name=actual.name, address=actual.address, id=str(uuid4()),
                           scope=provider.cluster, node=base.template.node, vmid=actual.vmid, mac=actual.mac,
                           identity=slot + "/" + uid, spec=builds.spec(base, recipe), state="FAILED",
                           disks=disks.evidence(recipe.machine(actual, provider), host))
                actual = replace(actual, build=row)
                from inventories.default.recipes import members
                selected = members([actual], {("proxmox", provider.cluster): provider})
                _, variables = host_entry(*selected[0])
                self.assertEqual(variables["recipe_family"], key)
                op = builds.Operation(None, row, "owner", "create")
                site = infrastructure([provider], selected, self.key, devices={"dns-recursive01": "192.0.2.2",
                                      "dns-recursive02": "192.0.2.3"}, plans=[actual] if kind == "lxc" else [],
                                      operation=op)
                if kind == "lxc":
                    config, guest = site.containers[actual.name]
                    self.assertIs(config.container_recipes[actual.name].operation, op)
                else:
                    _, target = site.host(actual.name)
                    guest = target.vm
                    self.assertIs(target.recipe.operation, op)
                    self.assertEqual(guest.expected_machine_id, uid)
                    if key == "log":
                        self.assertEqual(guest.data_disks[0].volume_id, volumes[1][1])
                        self.assertTrue(guest.data_disks[0].retain)
                        self.assertEqual(guest.data_disks[0].serial, variables["vector_disk_serial"])
                self.assertEqual(guest.expected_root_volume, root)
                op.check_identity(host)
                with self.assertRaisesRegex(OperationError, "volumes changed"):
                    op.check_identity(replace(host, volumes=()))

    def test_local_journal_recovers_committed_reservation_without_another_post(self):
        request = dict(request_id=str(uuid4()), family="check-vm", lease_id=str(uuid4()))
        path = self.home / "create-check-vm.json"
        path.write_text(json.dumps(request))
        row = dict(request, name="check-vm01", address="192.0.2.2", scope="east", node="pve",
                   vmid=101, state="RESERVED")
        api = SimpleNamespace(rows=lambda kind, **query: [row] if query == {"request_id": request["request_id"]} else [])
        with patch.object(builds, "get_paths", return_value=SimpleNamespace(var=self.home)):
            self.assertEqual(builds.reserve(api, request["family"]), (row, request["lease_id"]))
        self.assertFalse(path.exists())

    def test_pinned_key_never_silently_changes(self):
        with patch.object(bootstrap, "get_paths", return_value=SimpleNamespace(var=self.home)):
            row = dict(id=str(uuid4()), address="192.0.2.2", ssh_public_key=host_key(b"a"),
                       ssh_fingerprint=bootstrap.fingerprint(host_key(b"a")))
            bootstrap.pin(row)
            changed = dict(row, ssh_public_key=host_key(b"b"), ssh_fingerprint=bootstrap.fingerprint(host_key(b"b")))
            with self.assertRaises(OperationError):
                bootstrap.pin(changed)
            with self.assertRaises(OperationError):
                bootstrap.remove_key(changed)
            bootstrap.remove_key(row)
            self.assertFalse(bootstrap.key_file(row["id"]).exists())

    def test_numbers_use_global_history_and_only_local_slots(self):
        used = dict(names={"check-vm03", "check-vm99"}, ids={100}, macs=set())
        rows = [dict(scope="other", vmid=101, family="check-vm", serial=100, name="different-name", mac="02:00:00:00:00:01")]
        floor, vmid, mac = builds.choose(used, rows, self.provider, "check-vm", 7)
        self.assertEqual((floor, vmid), (100, 101))
        self.assertNotEqual(mac, rows[0]["mac"])

    def test_unbound_reservation_cannot_control_power(self):
        row = dict(name="check-lxc01", state="FAILED", scope="east", node="pve", vmid=101, identity=None)
        for action in ("stop", "start", "in", "out"):
            with self.subTest(action=action), self.assertRaisesRegex(OperationError, "no bound guest"):
                builds.Operation(None, row, "owner", action).run()

    def test_retirement_requires_ownership_of_every_disposable_volume(self):
        row = dict(name="log02", state="FAILED", scope="east", node="pve", vmid=101,
                   identity="east/pve/101/" + str(uuid4()), kind="qemu")
        for devices in ([], [dict(slot="scsi0", retain=False), dict(slot="scsi1", retain=True)]):
            with self.subTest(devices=devices), self.assertRaisesRegex(OperationError, "before retirement"):
                builds.Operation(None, dict(row, disks=devices), "owner", "delete").run()

    def test_interrupted_disk_initialization_never_repeats_format(self):
        guest = Placement("log02", "192.0.2.2", 111, "qemu", "02:00:00:00:00:01",
                          scope=self.provider.cluster, build={"disks": []})
        server = RECIPES["log"].machine(guest, self.provider)
        host = SimpleNamespace(volumes=(("scsi0", "ssd:root"), ("scsi1", "hdd:data")))
        row = {"disks": disks.evidence(server, host)}
        op = SimpleNamespace(server=server, row=row, update=lambda state, **values: row.update(values))
        calls = []

        def guest_command(record, script, **options):
            uuid = record["disks"][1]["uuid"]
            calls.append((uuid, script.splitlines()[0].split()[-1]))
            return SimpleNamespace(returncode=int(len(calls) == 1))

        with patch.object(disks, "run_guest", guest_command):
            with self.assertRaisesRegex(OperationError, "not verified"):
                disks.prepare(op, host)
            disks.prepare(op, host)
            disks.prepare(op, host, readonly=True)
        expected = row["disks"][1]["uuid"]
        self.assertEqual(calls, [(expected, mode) for mode in ("initialize", "mount", "verify")])
