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
        result = self.render()["cloud"]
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

    def test_components_come_from_service_assignments_and_preserve_shutdown_opt_in(self):
        self.groups.update(svc_dns_recursive=["worker"], svc_zabbix_agent=["worker"])
        self.hosts["worker"]["talos_dns_probe_zone"] = "example.test."
        policy = self.render()["cloud"]["vms"]["worker"]["operations"]
        self.assertEqual(policy, {
            "components": ["dns-recursive", "monitoring"], "dns_zone": "example.test."
        })
        self.hosts["worker"]["talos_services"] = {}
        self.assertEqual(self.render()["cloud"]["vms"]["worker"]["operations"]["services"], {})
        self.groups["svc_dns_authoritative"] = ["worker"]
        with self.assertRaises(AnsibleFilterError):
            self.render()

    def test_preinstalled_machine_has_no_vm_or_image_authority(self):
        uuid = "92bd45a2-b69d-4a1f-8fc9-09eeafdd14f6"
        self.hosts["worker"]["physical_uuid"] = uuid
        with self.assertRaises(AnsibleFilterError):
            self.render()
        del self.hosts["worker"]["proxmox_vm"]
        del self.groups["platform_vm"], self.groups["provider_proxmox"]
        self.groups["platform_physical"] = ["worker"]
        result = self.render()
        self.assertFalse(result["cloud"]["vms"])
        self.assertEqual(result["machines"]["worker"]["uuid"], uuid)
        self.groups["os_ubuntu"] = ["worker"]
        with self.assertRaises(AnsibleFilterError):
            self.render()
