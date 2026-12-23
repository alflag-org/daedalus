from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from talos import ConfigurationError, OperationError, VerifiedHost

from inventories.default.assignments import Assignment, FOUNDATION
from inventories.default.assignments.dns import dns_assignment
from inventories.default.placements import physical
from inventories.default.recipe import Recipe


class DirectAnswerTest(TestCase):
    def test_dns_requires_a_valid_probe(self):
        with self.assertRaises(ConfigurationError):
            dns_assignment(recursive=False, probe_zone="invalid")
        with self.assertRaisesRegex(ValueError, "SOA probe"):
            Recipe(machine=physical, assignments=(FOUNDATION, Assignment("resolver", ("dns-recursive",)),))

    def test_direct_response(self):
        for result in ("valid", "servfail", "wrong-zone", "missing-ra"):
            with self.subTest(result=result):
                self.check_answer(result)

    def check_answer(self, result):
        import dns.flags
        import dns.message
        import dns.query
        import dns.rcode
        import dns.rrset

        def response(query, server, timeout):
            assert server == "192.0.2.24" and query.flags & dns.flags.RD
            reply = dns.message.make_response(
                query, recursion_available=result != "missing-ra"
            )
            if result == "servfail":
                reply.set_rcode(dns.rcode.SERVFAIL)
            owner = "wrong.test." if result == "wrong-zone" else "example.test."
            reply.answer.append(
                dns.rrset.from_text(
                    owner, 60, "IN", "SOA", "ns.test. hostmaster.test. 1 2 3 4 5"
                )
            )
            return reply, False

        resolver = dns_assignment(recursive=True, probe_zone="example.test.")
        recipe = Recipe(machine=physical, assignments=(FOUNDATION, replace(resolver, name="resolver"),))
        host = VerifiedHost("worker", "192.0.2.24", "test", "lab/test")
        with patch.object(dns.query, "udp_with_fallback", response):
            if result == "valid":
                recipe.verify(host)
            else:
                with self.assertRaises(OperationError):
                    recipe.verify(host)
