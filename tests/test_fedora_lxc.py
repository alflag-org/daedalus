from hashlib import sha256
from pathlib import Path
from tarfile import TarFile, TarInfo
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts import fedora_lxc


class ContainerArchiveTests(TestCase):
    def test_first_boot_unit_survives_the_distribution_preset(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        source, target = root / "rootfs.tar.xz", root / "prepared.tar.gz"
        with TarFile.open(source, "w:xz") as archive:
            archive.addfile(TarInfo("./etc/fedora-release"))
        with patch.object(fedora_lxc, "ROOTFS_SHA256", sha256(source.read_bytes()).hexdigest()):
            fedora_lxc.prepare(source, target)
        with TarFile.open(target) as archive:
            self.assertTrue(archive.getmember("./etc/fedora-release").isfile())
            link = archive.getmember("./etc/systemd/system/multi-user.target.wants/talos-first-boot.service")
            self.assertTrue(link.issym())
            self.assertTrue(archive.extractfile(link).read())
            policy = archive.extractfile("./etc/systemd/system-preset/00-daedalus.preset").read()
            self.assertIn(b"enable talos-first-boot.service", policy.splitlines())

    def test_unknown_rootfs_cannot_create_an_archive(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        source, target = root / "rootfs.tar.xz", root / "prepared.tar.gz"
        source.write_bytes(b"truncated")
        with self.assertRaises(ValueError):
            fedora_lxc.prepare(source, target)
        self.assertFalse(target.exists())
