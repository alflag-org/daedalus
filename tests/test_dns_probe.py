from dataclasses import replace
from unittest import TestCase
from unittest.mock import patch

from talos import ConfigurationError, OperationError, VerifiedHost

from inventories.default.placements import physical
from inventories.default.recipe import Recipe
from inventories.default.services import Service
from inventories.default.services.dns import dns_service


class DirectAnswerTest(TestCase):
    def test_dns_requires_a_valid_probe(self):
        with self.assertRaises(ConfigurationError):
            dns_service(recursive=False, probe_zone="invalid")
        with self.assertRaisesRegex(ValueError, "SOA probe"):
            Recipe(machine=physical, services=(Service("resolver", ("dns-recursive",)),))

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

        resolver = dns_service(recursive=True, probe_zone="example.test.")
        recipe = Recipe(machine=physical, services=(replace(resolver, name="resolver"),))
        host = VerifiedHost("worker", "192.0.2.24", "test")
        with patch.object(dns.query, "udp_with_fallback", response):
            if result == "valid":
                recipe.verify(host)
            else:
                with self.assertRaises(OperationError):
                    recipe.verify(host)
