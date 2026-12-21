from unittest import TestCase
from unittest.mock import patch

from talos import OperationError
from scripts.dns_probe import probe_dns


class DirectAnswerTest(TestCase):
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

        with patch.object(dns.query, "udp_with_fallback", response):
            if result == "valid":
                probe_dns("192.0.2.24", "example.test.", recursive=True)
            else:
                with self.assertRaises(OperationError):
                    probe_dns("192.0.2.24", "example.test.", recursive=True)
