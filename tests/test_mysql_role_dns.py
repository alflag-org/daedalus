import importlib.util
from pathlib import Path
import unittest

from ansible.errors import AnsibleFilterError

from roles.components.mysql_role_dns.filter_plugins.serial import (
    mysql_role_dns_aliases,
    mysql_role_dns_converged_serial,
)


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "roles/dns_authoritative/files/update-mysql-role-dns.py"
SPEC = importlib.util.spec_from_file_location("update_mysql_role_dns", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class MySQLRoleDnsTests(unittest.TestCase):
    def test_aliases_follow_a_role_switch(self):
        aliases = mysql_role_dns_aliases("two.test", "one.test.")
        self.assertEqual(
            MODULE.role_records(aliases, 45),
            "; Managed from MySQL InnoDB ReplicaSet runtime status.\n"
            "mysql-shared-primary 45 IN CNAME two.test.\n"
            "mysql-shared-replica 45 IN CNAME one.test.\n",
        )

    def test_missing_replica_is_removed_and_checked_for_absence(self):
        aliases = mysql_role_dns_aliases("two.test", "")
        self.assertIsNone(aliases["mysql-shared-replica"])
        records = MODULE.role_records(aliases, 45)
        self.assertIn("mysql-shared-primary", records)
        self.assertNotIn("mysql-shared-replica", records)

    def test_duplicate_target_and_ambiguous_serial_fail_closed(self):
        with self.assertRaises(AnsibleFilterError):
            mysql_role_dns_aliases("one.test", "ONE.test.")
        with self.assertRaisesRegex(AnsibleFilterError, "ambiguous"):
            mysql_role_dns_converged_serial([0, 2147483648])
