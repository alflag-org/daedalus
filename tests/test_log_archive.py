import gzip
from pathlib import Path
import tempfile
import unittest

from roles.log_archive.files.archive import archive


class ArchiveTests(unittest.TestCase):
    root = "/logs"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name)
        self.relative = Path("2026/01/01/app01/05.jsonl")
        self.source = self.state / "source"
        self.source.write_bytes(b"first\n")
        self.objects = {}

    def transfer(self, compressed, name, digest):
        self.objects[str(name)] = gzip.decompress(compressed.read_bytes())

    def command(self, script):
        raise OSError("NAS unavailable")

    def test_unverified_retirement_preserves_log(self):
        with self.assertRaises(OSError):
            archive(self.source, self.relative, self.state, self, float("inf"))
        self.assertEqual(self.source.read_bytes(), b"first\n")

    def test_late_append_preserves_first_object(self):
        archive(self.source, self.relative, self.state, self, 0)
        self.source.write_bytes(b"first\nlate\n")
        archive(self.source, self.relative, self.state, self, 0)
        archive(self.source, self.relative, self.state, self, 0)
        self.assertEqual(list(self.objects.values()), [b"first\n", b"first\nlate\n"])

    def test_change_during_transfer_preserves_both_versions(self):
        original = self.transfer

        def transfer(*args):
            original(*args)
            self.source.write_bytes(b"changed\n")

        self.transfer = transfer
        with self.assertRaises(RuntimeError):
            archive(self.source, self.relative, self.state, self, float("inf"))
        self.assertTrue(self.source.exists())
        self.transfer = original
        archive(self.source, self.relative, self.state, self, 0)
        self.assertEqual(list(self.objects.values()), [b"first\n", b"changed\n"])
