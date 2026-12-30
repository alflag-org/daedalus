"""Environment policy for explicitly authorized ReplicaSet operations."""

import unittest
from types import SimpleNamespace

from inventories.default.assignments.mysql import check_placement, topology_operation


def member(name, *groups, components=()):
    return SimpleNamespace(name=name), SimpleNamespace(extra_groups=groups, components=components)


MEMBERS = [
    member("db-a", "svc_mysql"), member("db-b", "svc_mysql"),
    member("app", "mysql_router_clients"),
    *(member(f"{role}-{number}", components=(role,))
      for role in ("dns-authoritative", "dns-recursive") for number in range(2)),
]


class MySQLTopologyTests(unittest.TestCase):
    def test_container_routers_require_a_game_service_and_no_database(self):
        container = SimpleNamespace(platform="lxc", release=45, zone="infra")
        recipe = SimpleNamespace(extra_groups=("svc_mysql",), service_components=set(), on_create="standby", routes={})
        check_placement(recipe, container)
        for groups in (("mysql_router_clients",), ("svc_mysql", "mysql_router_clients")):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                recipe.extra_groups = groups
                check_placement(recipe, container)

        recipe.extra_groups = ("mysql_router_clients",)
        recipe.service_components = {"gameap-panel"}
        check_placement(recipe, container)
        recipe.extra_groups += ("svc_mysql",)
        with self.assertRaises(ValueError):
            check_placement(recipe, container)

    def test_only_the_named_survivor_can_receive_emergency_authorization(self):
        hosts, inputs = topology_operation(MEMBERS, "failover", "db-b", fenced="db-a", confirmation="force:db-b")
        self.assertEqual(hosts, ["db-b"])
        self.assertEqual(inputs["mysql_target_primary"], hosts[0])
        self.assertEqual(inputs["mysql_failover_fenced_primary"], "db-a")
        for former, confirmation in (("db-a", "force:db-a"), ("db-a", None), ("db-b", "force:db-b"),
                                     ("app", "force:db-b"), (None, "force:db-b")):
            with self.subTest(former=former, confirmation=confirmation), self.assertRaises(ValueError):
                topology_operation(MEMBERS, "failover", "db-b", fenced=former, confirmation=confirmation)

    def test_planned_switch_locks_both_members_and_requires_verification_targets(self):
        hosts, inputs = topology_operation(MEMBERS, "switchover", "db-b")
        self.assertEqual(hosts, ["db-a", "db-b"])
        self.assertEqual(inputs, {"mysql_target_primary": "db-b"})
        for index in (0, 2, 3, 5):
            with self.subTest(index=index), self.assertRaises(ValueError):
                topology_operation(MEMBERS[:index] + MEMBERS[index + 1:], "switchover", "db-b")

    def test_inspection_works_without_dns_or_router_but_never_authorizes_promotion(self):
        hosts, inputs = topology_operation(MEMBERS[:2], "status", "db-b")
        self.assertEqual(hosts, ["db-b"])
        self.assertEqual(inputs, {"mysql_replicaset_status_host": "db-b", "mysql_expected_primary": "db-b"})
        with self.assertRaises(ValueError):
            topology_operation(MEMBERS, "status", "db-b", fenced="db-a", confirmation="force:db-b")
        with self.assertRaises(ValueError):
            topology_operation(MEMBERS, "switchover", "all")
