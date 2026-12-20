from unittest import TestCase

from ansible.errors import AnsibleFilterError

from roles.components.talos.filter_plugins.cloud import providers
from scripts.target import select


class AllocationTest(TestCase):
    def setUp(self):
        self.templates = {
            "image": {
                "node": "node1",
                "storage": "images",
                "import_storage": "staging",
                "vmid": 9000,
            },
        }
        self.sources = {
            "east": {"type": "proxmox", "url": "https://east.example", "cluster": "east-cluster",
                     "templates": self.templates}
        }
        self.images = {"image": {"release": 99, "build": "1.1", "sha256": "c" * 64}}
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
                "talos_recipe": {"services": {}},
                "proxmox_vm": {
                    "provider": "east",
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
        return providers(
            self.sources,
            self.images,
            self.hosts,
            self.groups,
            ["192.0.2.2"],
            key,
        )

    def test_only_explicit_guests_inherit_network_and_image(self):
        self.hosts["other"] = {"ansible_host": "192.0.2.11"}
        self.groups["all"].append("other")
        result = self.render()["east"]["cloud"]
        self.assertEqual(list(result["vms"]), ["worker"])
        self.assertEqual(result["vms"]["worker"]["address"], "192.0.2.10/24")
        self.assertEqual(result["templates"]["image"]["build"], "1.1")

    def test_same_release_generations_do_not_retarget_hosts(self):
        self.templates["next"] = {**self.templates["image"], "vmid": 9001}
        self.images["next"] = {"release": 99, "build": "1.2", "sha256": "d" * 64}
        cloud = self.render()["east"]["cloud"]
        self.assertEqual(cloud["templates"]["next"]["build"], "1.2")
        self.assertEqual(cloud["templates"]["image"]["build"], "1.1")
        self.assertEqual(cloud["vms"]["worker"]["template"], "image")
        self.templates["next"]["vmid"] = 111
        with self.assertRaises(AnsibleFilterError):
            self.render()

    def test_image_only_provider_needs_no_operator_key(self):
        del self.hosts["worker"]["proxmox_vm"]
        self.assertIn("image", self.render("")["east"]["cloud"]["templates"])
        del self.images["image"]
        with self.assertRaises(AnsibleFilterError):
            self.render("")

    def test_allocations_are_scoped_to_the_reviewed_provider(self):
        self.sources["west"] = {**self.sources["east"], "cluster": "west-cluster", "url": "https://west.example"}
        result = self.render()
        self.assertIn("worker", result["east"]["cloud"]["vms"])
        self.assertFalse(result["west"]["cloud"]["vms"])
        self.assertNotIn("provider", result["east"]["cloud"]["vms"]["worker"])
        self.hosts["worker"]["proxmox_vm"]["provider"] = "other"
        with self.assertRaises(AnsibleFilterError):
            self.render()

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

    def test_recipe_uses_inventory_components_and_all_declared_bindings(self):
        self.groups.update(svc_dns_recursive=["worker"], svc_zabbix_agent=["worker"])
        self.hosts["worker"]["talos_dns_probe_zone"] = "example.test."
        recipe = {
            "on_create": "serving",
            "services": {"api": {"type": "atlas", "command": "api-routing"}},
            "monitoring": "monitor",
            "lifecycle": "allocation",
        }
        self.hosts["worker"]["talos_recipe"] = recipe
        policy = self.render()["east"]["cloud"]["vms"]["worker"]["operations"]
        self.assertEqual(policy, {
            **recipe, "components": ["dns-recursive", "monitoring"], "dns_zone": "example.test."
        })
        self.groups["svc_dns_authoritative"] = ["worker"]
        with self.assertRaises(AnsibleFilterError):
            self.render()

    def test_refuse_incomplete_or_conflicting_recipe(self):
        for recipe in [None, {}, {"services": []}, {"services": {}, "on_create": "serving"},
                       {"services": {}, "components": ["monitoring"]}]:
            self.hosts["worker"]["talos_recipe"] = recipe
            with self.subTest(recipe=recipe), self.assertRaises(AnsibleFilterError):
                self.render()

    def test_unallocated_vm_cannot_enter_the_controller_config(self):
        guest = self.hosts["worker"]["proxmox_vm"]
        for field in ("vmid", "bridge"):
            with self.subTest(field=field):
                self.hosts["worker"]["proxmox_vm"] = {**guest, field: None}
                with self.assertRaises(AnsibleFilterError):
                    self.render()

    def test_daemon_is_selected_without_panel_or_admission(self):
        self.groups["svc_gameap_daemon"] = ["worker"]
        policy = self.render()["east"]["cloud"]["vms"]["worker"]["operations"]
        self.assertEqual(policy, {"services": {}, "components": ["gameap-daemon"]})
        self.hosts["worker"]["services_gameap_daemon_install_only"] = True
        self.hosts["worker"]["talos_recipe"]["services"] = {"game": {"type": "atlas", "command": "admit"}}
        with self.assertRaises(AnsibleFilterError):
            self.render()
        self.hosts["worker"]["talos_recipe"]["services"] = {}
        self.groups["svc_gameap_panel"] = ["worker"]
        with self.assertRaises(AnsibleFilterError):
            self.render()

    def test_monitoring_assignment_requires_enrollment_binding(self):
        self.groups["svc_zabbix_agent"] = ["worker"]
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
        self.assertFalse(result["east"]["cloud"]["vms"])
        self.assertEqual(result["physical"]["machines"]["worker"]["uuid"], uuid)
        self.groups["os_ubuntu"] = ["worker"]
        with self.assertRaises(AnsibleFilterError):
            self.render()

    def test_manual_plan_tracks_the_deployed_generation_and_component_order(self):
        self.groups.update(svc_dns_recursive=["worker"], svc_zabbix_agent=["worker"])
        self.hosts["worker"].update(
            ansible_host_key_checking=True, application_services=["api"],
            talos_dns_probe_zone="example.test.", talos_recipe={"services": {}, "monitoring": "monitor"},
        )
        deployed = self.render()
        plan = select("worker", self.hosts, self.groups, deployed, self.render)
        self.assertEqual(plan["components"], ["dns-recursive", "applications", "monitoring"])
        self.images["image"]["build"] = "1.2"
        with self.assertRaises(ValueError):
            select("worker", self.hosts, self.groups, deployed, self.render)

    def test_only_unallocated_ubuntu_hosts_can_use_the_legacy_path(self):
        deployed = self.render()
        self.groups.update(os_ubuntu=["worker"], svc_zabbix_agent=["worker"])
        host = self.hosts["worker"]
        host.update(os_distribution="Ubuntu", ansible_host_key_checking=True,
                    ubuntu_components={}, group_names=list(self.groups))
        with self.assertRaises(ValueError):
            select("worker", self.hosts, self.groups, {}, self.render)
        del host["proxmox_vm"], host["talos_recipe"]
        with self.assertRaises(ValueError):
            select("worker", self.hosts, self.groups, deployed, self.render)
        self.assertEqual(select("worker", self.hosts, self.groups, {}, self.render)["components"], ["monitoring"])
        self.groups["worker"] = ["worker"]
        with self.assertRaises(ValueError):
            select("worker", self.hosts, self.groups, {}, self.render)
