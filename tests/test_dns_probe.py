from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from talos import ConfigurationError, OperationError, VerifiedHost
from themis.dns.probe import ProbeError

from inventories.default.assignments import Assignment
from inventories.default.assignments.dns import dns_assignment
from inventories.default.placements import physical
from inventories.default.recipe import Recipe


class DirectAnswerTest(TestCase):
    def test_dns_requires_a_valid_probe(self):
        with self.assertRaises(ConfigurationError):
            dns_assignment(recursive=False, probe_zone="invalid")
        with self.assertRaisesRegex(ValueError, "SOA probe"):
            Recipe(machine=physical, assignments=(Assignment("resolver", ("dns-recursive",)),))

    def test_assignment_probes_selected_member_and_rejects_failed_admission(self):
        resolver = dns_assignment(recursive=True, probe_zone="example.test.")
        recipe = Recipe(machine=physical, assignments=(replace(resolver, name="resolver"),))
        host = VerifiedHost("worker", "192.0.2.24", "test", "lab/test")
        with patch("inventories.default.assignments.dns.probe_soa", side_effect=ProbeError("bad SOA")) as probe:
            with self.assertRaisesRegex(OperationError, "bad SOA"):
                recipe.verify(host)
        probe.assert_called_once_with(host.address, "example.test.", recursive=True)
