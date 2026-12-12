from unittest import TestCase

from ansible.errors import AnsibleFilterError

from roles.components.talos.filter_plugins.cloud import cloud_config


class AllocationTest(TestCase):
    def setUp(self):
        self.templates = {
            "image": {
                "node": "node1",
                "storage": "images",
                "import_storage": "staging",
                "release": 99,
                "vmid": 9000,
            },
        }
        self.groups = {
            name: ["worker"]
            for name in ("default", "all", "platform_vm", "provider_proxmox", "infra")
        }
        self.hosts = {
            "worker": {
                "os_distribution": "Fedora",
                "fedora_release": "99",
                "ansible_host": "192.0.2.10",
                "network_address": "192.0.2.10/24",
                "network_gateway": "192.0.2.1",
                "proxmox_vm": {
                    "template": "image",
                    "vmid": 111,
                    "cores": 2,
                    "memory_mib": 2048,
                    "disk_gib": 10,
                    "bridge": "lab",
                },
            }
        }

    def render(self, key="ssh-ed25519 public"):
        return cloud_config(
            self.templates,
            {"99": {"build": "1.1", "sha256": "c" * 64}},
            self.hosts,
            self.groups,
            ["192.0.2.2"],
            key,
        )

    def test_only_explicit_guests_inherit_network_and_image(self):
        self.hosts["other"] = {"ansible_host": "192.0.2.11"}
        self.groups["all"].append("other")
        result = self.render()
        self.assertEqual(list(result["vms"]), ["worker"])
        self.assertEqual(result["vms"]["worker"]["address"], "192.0.2.10/24")
        self.assertEqual(result["templates"]["image"]["build"], "1.1")

    def test_duplicate_with_unmanaged_address(self):
        self.hosts["switch"] = {"ansible_host": "192.0.2.10"}
        self.groups["all"].append("switch")
        with self.assertRaises(AnsibleFilterError):
            self.render()

    def test_reject_unsafe_membership(self):
        for group in ("os_ubuntu", "platform_lxc", "dmz", "svc_mysql"):
            with self.subTest(group=group), self.assertRaises(AnsibleFilterError):
                self.groups[group] = ["worker"]
                try:
                    self.render()
                finally:
                    del self.groups[group]

    def test_reject_mismatched_image(self):
        self.hosts["worker"]["fedora_release"] = "98"
        with self.assertRaises(AnsibleFilterError):
            self.render()

    def test_do_not_render_private_keys(self):
        with self.assertRaises(AnsibleFilterError):
            self.render("-----BEGIN OPENSSH PRIVATE KEY-----")
