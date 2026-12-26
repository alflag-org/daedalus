from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase

from talos import ConfigurationError

from inventories.default.recipes import RECIPES, build_recipe
from roles.services.zabbix_api.files.vector import enrollment, retire
from roles.vector.files.verify_delivery import delivered
from scripts.acceptance import check_services


class BuildPolicyTest(TestCase):
    def test_duplicate_owner_and_unsupported_service_are_rejected(self):
        def member(family):
            peer = SimpleNamespace(name=family + "01", provider=SimpleNamespace(location="lab"))
            return peer, RECIPES[family]

        peers = [member("log"), member("app"), member("web-mcplay")]
        for family in ("app", "log", "web-mcplay", "game-node", "mysql-shared"):
            with self.subTest(family=family), self.assertRaises(ConfigurationError):
                check_services(build_recipe(RECIPES[family]), peers, location="lab")
        check_services(build_recipe(RECIPES["app"]), peers, location="lab", target="app01")
        check_services(build_recipe(RECIPES["web-mcplay"]), peers, location="lab", target="web-mcplay01")

    def test_new_guest_requires_enrollment_and_local_delivery(self):
        peer = SimpleNamespace(name="log01", provider=SimpleNamespace(location="lab"))
        peers = [(peer, RECIPES["log"])]
        recipe = RECIPES["check-lxc"]
        with self.assertRaises(ConfigurationError):
            check_services(recipe, peers, location="lab")
        with self.assertRaises(ConfigurationError):
            check_services(build_recipe(recipe), peers, location="other")
        check_services(build_recipe(recipe), peers, location="lab")


class ReceiptTest(TestCase):
    def test_only_matching_complete_recent_rows_cross_the_receipt_hour(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        now = datetime(2026, 1, 2, tzinfo=UTC)
        started = now - timedelta(seconds=15)
        token = "a" * 32
        path = root / "2026/01/01/guest01/23.jsonl"
        path.parent.mkdir(parents=True)
        event = dict(host="guest01", source="journald", service="daedalus-acceptance",
                     message=token, received_at=(now - timedelta(seconds=2)).isoformat())

        def seen():
            return delivered(root, "guest01", token, started, now)

        with path.open("w") as stream:
            for row in [dict(event, host="another"), dict(event, message="b" * 32),
                        dict(event, received_at=(started - timedelta(seconds=1)).isoformat())]:
                print(json.dumps(row), file=stream)
            stream.write(json.dumps(event))
        self.assertFalse(seen())
        with path.open("a") as stream:
            stream.write("\n")
        self.assertTrue(seen())
        self.assertFalse(delivered(root, "guest01", "heartbeat", started, now))

    def test_heartbeat_cannot_follow_a_link_to_another_hosts_records(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        now = datetime(2026, 1, 2, tzinfo=UTC)
        current = root / "2026/01/02/guest01/00.jsonl"
        current.parent.mkdir(parents=True)
        target = root / "other"
        target.write_text(json.dumps(dict(host="guest01", source="heartbeat", service="vector",
                                          message="Vector heartbeat", received_at=now.isoformat())) + "\n")
        current.symlink_to(target)
        self.assertFalse(delivered(root, "guest01", "heartbeat", now, now))


class Monitor:
    check = False

    def __init__(self):
        self.host = {
            "hostid": "1", "status": "0", "tls_accept": "2", "tls_connect": "2",
            "tags": [{"tag": "managed-by", "value": "provisioning"}, {"tag": "daedalus-slot", "value": "lab/n/123"}],
            "interfaces": [{"interfaceid": "2", "type": "1", "main": "1", "ip": "192.0.2.3", "useip": "1"}],
        }
        self.changes = []

    def call(self, method, params):
        assert method == "host.get"
        return [self.host]

    def change(self, method, params):
        assert method == "host.update" and params["hostid"] == self.host["hostid"]
        interface, = params["interfaces"]
        assert interface["interfaceid"] == self.host["interfaces"][0]["interfaceid"]
        self.changes.append(method)
        self.host["status"] = str(params["status"])
        self.host["interfaces"][0].update(interface)


class RetirementTest(TestCase):
    def test_retirement_disables_monitoring_and_releases_ip_in_one_update(self):
        for status in ("0", "1"):
            with self.subTest(status=status):
                api = Monitor()
                api.host["status"] = status
                for _ in range(2):
                    retire(api, "guest", "lab/n/123", "192.0.2.3")
                self.assertEqual(api.changes, ["host.update"])
                self.assertEqual(api.host["status"], "1")
                interface, = api.host["interfaces"]
                self.assertEqual((interface["useip"], interface["ip"], interface["dns"]),
                                 ("0", "", "guest.retired.invalid"))

    def test_retirement_refuses_to_replace_additional_interfaces(self):
        api = Monitor()
        api.host["interfaces"].append({"interfaceid": "3"})
        with self.assertRaises(ValueError):
            retire(api, "guest", "lab/n/123", "192.0.2.3")
        self.assertEqual(api.changes, [])

    def test_foreign_slot_or_key_never_adopts_an_existing_registration(self):
        api = Monitor()
        with self.assertRaises(ValueError):
            retire(api, "guest", "lab/n/456", "192.0.2.3")
        with self.assertRaises(ValueError):
            enrollment(api, {"slot": "lab/n/123", "senders": {"guest": "lab"}, "psk": "b" * 64}, "guest", "192.0.2.3")
        self.assertEqual(api.changes, [])
