from contextlib import redirect_stderr
from datetime import UTC, datetime
import gzip
import io
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from roles.log_archive.files import archive as job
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

    def test_failed_transfer_preserves_log_without_record(self):
        self.transfer = lambda *args: self.command("")
        with self.assertRaises(OSError):
            archive(self.source, self.relative, self.state, self)
        self.assertEqual(self.source.read_bytes(), b"first\n")
        self.assertFalse((self.state / self.relative.with_suffix(".json")).exists())

    def test_late_append_preserves_first_object(self):
        archive(self.source, self.relative, self.state, self)
        self.source.write_bytes(b"first\nlate\n")
        archive(self.source, self.relative, self.state, self)
        archive(self.source, self.relative, self.state, self)
        self.assertEqual(list(self.objects.values()), [b"first\n", b"first\nlate\n"])

    def test_append_after_final_stat_is_preserved_and_archived(self):
        self.command = lambda script: None
        fingerprint = job.fingerprint
        calls = 0

        def append_after_stat(info):
            nonlocal calls
            identity = fingerprint(info)
            calls += 1
            if calls == 3:
                with self.source.open("ab") as writer:
                    writer.write(b"late\n")
            return identity

        with patch.object(job, "fingerprint", append_after_stat):
            archive(self.source, self.relative, self.state, self)
        self.assertEqual(calls, 3)
        self.assertEqual(self.source.read_bytes(), b"first\nlate\n")
        self.assertEqual(list(self.objects.values()), [b"first\n"])
        archive(self.source, self.relative, self.state, self)
        self.assertEqual(list(self.objects.values()), [b"first\n", b"first\nlate\n"])
        self.assertEqual(self.source.read_bytes(), b"first\nlate\n")

    def test_metadata_change_requires_successful_verification(self):
        archive(self.source, self.relative, self.state, self)
        record = self.state / self.relative.with_suffix(".json")
        prior = record.read_bytes()
        info = self.source.stat()
        os.utime(self.source, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))
        with self.assertRaises(OSError):
            archive(self.source, self.relative, self.state, self)
        self.assertEqual(record.read_bytes(), prior)
        self.assertEqual(self.source.read_bytes(), b"first\n")
        self.command = lambda script: None
        archive(self.source, self.relative, self.state, self)
        self.assertNotEqual(record.read_bytes(), prior)
        self.assertEqual(len(self.objects), 1)

    def test_verified_copy_preserves_log(self):
        self.command = lambda script: None
        archive(self.source, self.relative, self.state, self)
        self.assertEqual(self.source.read_bytes(), b"first\n")

    def test_change_during_transfer_preserves_both_versions(self):
        original = self.transfer

        def transfer(*args):
            original(*args)
            self.source.write_bytes(b"changed\n")

        self.transfer = transfer
        with self.assertRaises(RuntimeError):
            archive(self.source, self.relative, self.state, self)
        self.assertTrue(self.source.exists())
        self.transfer = original
        archive(self.source, self.relative, self.state, self)
        self.assertEqual(list(self.objects.values()), [b"first\n", b"changed\n"])

    def _hours(self):
        self.enterContext(patch.object(job, "ROOT", self.state))
        self.enterContext(patch.object(job, "STATUS", self.state))
        self.enterContext(redirect_stderr(io.StringIO()))
        for name in ("app01/05", "app02/02", "app03/07"):
            path = self.state / f"2026/01/01/{name}.jsonl"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"closed\n")
            os.utime(path, (time.time() - 600,) * 2)

    def test_conflicts_do_not_block_other_hosts_or_mark_the_batch_successful(self):
        self._hours()
        original = self.transfer

        def transfer(compressed, name, digest):
            if name.parent.name != "app03":
                raise subprocess.CalledProcessError(1, ["ssh"])
            original(compressed, name, digest)

        self.transfer = transfer
        with self.assertRaises(RuntimeError):
            job.archive_hours(self)
        self.assertEqual(list(self.objects), ["2026/01/01/app03/07.jsonl.gz"])
        self.assertFalse((self.state / "success").exists())
        self.assertFalse((self.state / "app01.last").exists())
        self.assertEqual(int((self.state / "oldest").read_text()), datetime(2026, 1, 1, 2, tzinfo=UTC).timestamp())
        marker = self.state / "app03.last"
        marker.write_text("corrupt")
        self.transfer = original
        job.archive_hours(self)
        self.assertEqual(len(self.objects), 3)
        self.assertEqual(int(marker.read_text()), datetime(2026, 1, 1, 7, tzinfo=UTC).timestamp())
        self.assertTrue((self.state / "success").exists())
        self.assertEqual(int((self.state / "oldest").read_text()), 0)

    def test_transport_failure_stops_the_batch_without_retrying_each_hour(self):
        self._hours()
        calls = []

        def transfer(compressed, name, digest):
            calls.append(name)
            raise subprocess.CalledProcessError(255, ["ssh"])

        self.transfer = transfer
        with self.assertRaises(RuntimeError):
            job.archive_hours(self)
        self.assertEqual(calls, [Path("2026/01/01/app02/02.jsonl.gz")])
        self.assertFalse((self.state / "success").exists())
