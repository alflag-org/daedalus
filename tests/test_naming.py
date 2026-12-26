"""Verify creation, replay and selection independently of a hostname's spelling."""

from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import httpx
from talos import OperationError

from commands.host import ctl
from inventories.default import naming
from inventories.default.placements import Placement
from inventories.default.providers import PROVIDERS
from inventories.default.recipes import RECIPES
from scripts import builds


class NameTests(TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(builds, "get_paths", return_value=SimpleNamespace(var=self.home)))
        self.place = dict(family="app", location="west", scope="pve1", zone="dmz", kind="qemu")

    def test_templates_preserve_longer_numbers_and_check_issued_random_and_utc_fields(self):
        for template, serial, expected in (
            ("{family}{serial:02d}", 100, "app100"),
            ("{family}-{serial}", 2, "app-2"),
            ("{location}-{provider}-{zone}-{platform}-{serial:012d}", 1, "west-pve1-dmz-vm-000000000001"),
            ("{family}", None, "app"),
            ("gateway", None, "gateway"),
        ):
            with self.subTest(template=template):
                self.assertEqual(naming.expand(template, **self.place, serial=serial), expected)
        fields = dict(self.place, created_at="2026-01-02T01:23:45+09:00")
        issued = "job-20260101162345-c8b210"
        template = "job-{timestamp}-{random:6}"
        self.assertEqual(naming.expand(template, **fields, assigned=issued), issued)
        for wrong in ("job-20260102012345-c8b210", issued[:-1] + "-", issued + "a"):
            with self.assertRaises(ValueError):
                naming.expand(template, **fields, assigned=wrong)

    def test_invalid_names_are_rejected_before_reservation(self):
        for template in ("{family.__class__}", "host%02d", "a{serial:00d}", "job-{random:0}",
                         "{missing}", "{serial}", "end-", "x" * 64, "a{random:64}"):
            with self.subTest(template=template), self.assertRaises(ValueError):
                naming.expand(template, **self.place, serial=1)
        with self.assertRaises(ValueError):
            replace(RECIPES["app"], serial_scope="node")

    def test_scoped_floor_uses_registered_serial_and_ignores_a_misleading_suffix(self):
        provider = PROVIDERS["proxmox", "kng01-pve"]
        used = dict(ids=set(), macs=set(), names={"app02", "app999"})
        rows = [
            dict(name="app999", family="log", serial=None, scope=provider.cluster, location=provider.location),
            dict(name="server", family="app", serial=4, scope="other", location=provider.location),
            dict(name="east", family="app", serial=8, scope="elsewhere", location="east"),
        ]
        for i, row in enumerate(rows):
            row.update(mac=f"02:00:00:00:00:0{i}", vmid=110 + i)
        for scope, expected in (("global", 8), ("location", 4), ("provider", 2)):
            with self.subTest(scope=scope):
                self.assertEqual(builds.choose(used, rows, provider, "app", 0, scope)[0], expected)

    def test_fixed_alias_can_only_resume_its_own_nonretired_build(self):
        key = "check-vm"
        recipe = replace(RECIPES[key], name_template="gateway")
        policy = builds.FAMILIES[key]
        row = dict(name="gateway", family=key, name_template="gateway", serial=None, kind=policy.kind,
                   scope=policy.scope, location=PROVIDERS["proxmox", policy.scope].location,
                   spec=dict(zone=policy.zone), state="FAILED")

        def rows(resource, **filters):
            self.assertEqual((resource, filters), ("builds", dict(name="gateway", include_deleted=1)))
            return [row]

        api = SimpleNamespace(rows=rows)
        with patch.dict(RECIPES, {key: recipe}):
            self.assertIs(builds.reserve(api, key)[0], row)
            row["state"] = "READY"
            self.assertIs(builds.reserve(api, key)[0], row)
            for other in (dict(family="log"), dict(state="DELETED"), dict(serial=3), dict(location="other"), dict(scope="elsewhere")):
                with patch.dict(row, other), self.assertRaises(OperationError):
                    builds.reserve(api, key)

    def test_pending_request_uses_original_template_even_if_recipe_changes(self):
        fields = dict(request_id=str(uuid4()), lease_id=str(uuid4()), family="check-vm", name_template="lab-{serial}",
                      location="west", kind="qemu", scope="west-pve", spec={"zone": "infra"}, excluded_names=["lab-7"])
        path = self.home / "create-check-vm.json"
        path.write_text(json.dumps(fields))
        row = dict(fields, name="lab-8", address="192.0.2.2", node="node1", vmid=123,
                   state="RESERVED", serial=8, created_at="2026-01-02T01:23:45Z")
        del row["excluded_names"]
        api = SimpleNamespace(rows=lambda resource, **query: [row])
        with redirect_stdout(StringIO()):
            self.assertEqual(builds.reserve(api, "check-vm"), (row, fields["lease_id"]))
        self.assertFalse(path.exists())

    def test_cli_distinguishes_host_and_family_with_the_same_name(self):
        row = dict(name="check-vm", family="check-vm", location="lab", serial=None, serial_scope="global",
                   state="RESERVED", step=None, updated_at="2026-01-02T01:23:45Z", address="192.0.2.1",
                   scope="lab-pve", vmid=110, identity=None, id=str(uuid4()), node="node")

        def respond(request):
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.params[parameter], row["name"])
            return httpx.Response(200, json={"items": [row], "total": 1})

        def client():
            return httpx.Client(base_url="https://registry.example/", transport=httpx.MockTransport(respond))

        for option, parameter in (("--host", "name"), ("--family", "family")):
            with patch.object(ctl, "client", client), redirect_stdout(StringIO()) as output:
                self.assertEqual(ctl.main(["status", option, row["name"]]), 0)
            result = json.loads(output.getvalue())
            self.assertIsInstance(result, list if option == "--family" else dict)

    def test_imported_log_disk_keeps_its_original_serial(self):
        provider = PROVIDERS["proxmox", "kng01-pve"]
        host = Placement("log01", "192.0.2.44", 147, scope=provider.cluster)
        server = RECIPES["log"].machine(host, provider)
        self.assertEqual(server.disks[0].serial, "vector-log01")
