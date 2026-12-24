import io
import json
import unittest

from roles.vector.files.proxmox_journal import forward


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.output = io.StringIO()
        self.page = [
            {"ty": "cursor", "c": "a"},
            {"ty": "host", "h": "node"},
            {"t": 1000000, "p": 3, "id": "pvedaemon", "msg": "VM started\nnext line"},
            {"ty": "cursor", "c": "b"},
        ]

    def test_preserve_one_record_and_advance(self):
        self.assertEqual(forward(self.page, "node", "a", self.output), "b")
        line, = self.output.getvalue().splitlines()
        self.assertEqual(line[:3], "<3>")
        self.assertEqual(json.loads(line[3:])["msg"], self.page[2]["msg"])

    def test_reject_a_different_host_or_cursor_before_output(self):
        for node, cursor in [("other", "a"), ("node", "wrong")]:
            with self.assertRaises(ValueError):
                forward(self.page, node, cursor, self.output)
        self.assertEqual(self.output.getvalue(), "")

    def test_omit_credentials(self):
        self.page[2]["msg"] = "Authorization: PVEAPIToken=private-value"
        forward(self.page, "node", None, self.output)
        self.assertNotIn("private-value", self.output.getvalue())
