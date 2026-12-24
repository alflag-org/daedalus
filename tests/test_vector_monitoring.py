from datetime import UTC, datetime
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from roles.services.zabbix_agent.files.vector_persisted import persisted
from roles.services.zabbix_api.files.vector import managed_status, sender_scope


class VectorMonitoringTests(unittest.TestCase):
    def test_written_hours_cross_midnight_without_counting_empty_files_or_links(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            previous = root / "2026/01/01/app01/23.jsonl"
            current = root / "2026/01/02/app01/00.jsonl"
            for path in (previous, current):
                path.parent.mkdir(parents=True)
                path.touch()
            previous.write_bytes(b"{}\n")
            os.utime(previous, (10, 10))
            (current.parent.parent / "other").symlink_to(current.parent)
            midnight = datetime(2026, 1, 2, tzinfo=UTC)
            self.assertEqual(persisted(root, midnight), {"app01": 10})
            current.write_bytes(b"{}\n")
            os.utime(current, (20, 20))
            self.assertEqual(persisted(root, midnight), {"app01": 20})

    def test_limited_rollout_and_explicit_membership_changes(self):
        settings = dict(sync="", retire="", psk="", collectors=["receiver"], locations={"receiver": "site"},
                        hosts=["receiver", "local", "remote"], senders={"local": "site", "remote": "other", "new": "site"})
        self.assertEqual(sender_scope(settings, "receiver"), ["receiver", "local"])
        settings.update(hosts=["receiver"], sync="new")
        self.assertEqual(sender_scope(settings, "receiver"), ["new"])
        with self.assertRaises(ValueError):
            sender_scope(dict(settings, sync="remote"), "receiver")
        settings.update(sync="", retire="local")
        with self.assertRaises(ValueError):
            sender_scope(settings, "receiver")
        settings.update(senders={})
        self.assertEqual(sender_scope(settings, "receiver"), ["local"])

    def test_sender_history_is_retained_and_manual_edits_are_protected(self):
        desired = {"name": "test", "master_itemid": "9"}
        old = dict(desired, itemid="15", flags="0", templateid="0", status="0")
        old.update(managed_status(old, desired, "itemid", "1"))
        self.assertIsNone(managed_status(old, desired, "itemid", "1"))
        self.assertEqual(managed_status(old, desired, "itemid", "0"), {"itemid": "15", "status": "0"})
        for field in ("master_itemid", "name", "flags", "templateid"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                managed_status(dict(old, **{field: "4"}), desired, "itemid", "0")
