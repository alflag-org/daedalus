from base64 import b64encode
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from talos import ConfigurationError, ProxmoxProvider, Route, Template

from inventories.default import machines, network
from inventories.default.hosts import inventory
from inventories.default.machines import Guest, LXCReplacement, Physical
from inventories.default.recipes import DNSRecipe, StandardRecipe
from scripts.infrastructure import build_host_operations, infrastructure
from scripts.target import select, service_components


class SiteTests(TestCase):
    def setUp(self):
        self.key = Path(self.enterContext(TemporaryDirectory())) / "operator.pub"
        self.image = Template("image", 9000, "node1", "fast", "staging", 99, "1.1", "c" * 64)
        self.provider = ProxmoxProvider(alias="lab", cluster="east", url="https://east.example", templates=(self.image,))
        self.guest = Guest(
            name="worker", address="192.0.2.10", zone="infra", groups=("svc_gameap_daemon",),
            provider=self.provider, template=self.image, vmid=111, bridge="lab", cores=2, memory_mib=2048, disk_gib=10,
            recipe=StandardRecipe(services={}, install_only=True),
        )
        self.enterContext(patch.dict(network.ZONES, {"infra": {"cidr": "192.0.2.0/24", "gateway": "192.0.2.1"}}))
        self.enterContext(patch.dict(network.FEDORA_LXC, {}, clear=True))
        self.enterContext(patch.dict(network.UBUNTU, {name: (f"192.0.2.{i}", "infra")
                                                    for i, name in enumerate(network.RESOLVERS, 2)}, clear=True))
        self.enterContext(patch.dict(network.GROUPS, {"svc_zabbix_agent": ()}, clear=True))

    def test_guest_projection_matches_inventory_and_excludes_key_material(self):
        key = "ssh-ed25519 " + b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32).decode()
        self.key.write_text(key + " ops@example\n")
        site = infrastructure((self.provider,), (self.guest,), self.key)
        data = inventory((self.guest,))
        attrs = data["_meta"]["hostvars"]["worker"]
        provider, target = site.host("worker")
        self.assertEqual(provider.alias, "lab")
        self.assertTrue(callable(target.recipe.lifecycle))
        self.assertEqual((target.address, target.vm.vmid), (attrs["ansible_host"], attrs["proxmox_vmid"]))
        self.assertEqual((target.vm.address, target.vm.gateway), ("192.0.2.10/24", "192.0.2.1"))
        self.assertEqual(target.vm.dns, ("192.0.2.2", "192.0.2.3"))
        self.assertTrue(attrs["services_gameap_daemon_install_only"])
        self.assertNotIn(key, str(data))
        self.assertNotIn("worker", data["os_ubuntu"]["hosts"])

    def test_controller_reservation_is_not_a_power_target(self):
        self.key.write_text("ssh-ed25519 " + b64encode(
            b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32).decode())
        controller = replace(self.guest, name="control", vmid=112, address="192.0.2.11",
                             groups=(), recipe=StandardRecipe(services={}), controller=True)
        servers = (controller, self.guest)
        site = infrastructure((self.provider,), servers, self.key)
        self.assertEqual(site.host("control")[1].vm.vmid, controller.vmid)
        self.assertIsNone(site.host("control")[1].recipe.lifecycle)
        self.assertEqual(inventory(servers)["control_plane_nodes"]["hosts"], ["control"])
        with patch("scripts.infrastructure.SERVERS", servers), patch("scripts.infrastructure.build", return_value=site):
            operations = build_host_operations()
        with self.assertRaises(ConfigurationError):
            operations.host("control")
        self.assertEqual(operations.host("worker")[1].vm.vmid, self.guest.vmid)

    def test_replacement_reserves_a_separate_address_and_uses_the_other_resolver(self):
        source, peer = network.RESOLVERS
        self.enterContext(patch.dict(network.GROUPS, {"platform_lxc": (source, peer)}))
        self.enterContext(patch.dict(network.ZONES["infra"], {"vlan_id": 123}))
        self.key.write_text("ssh-ed25519 " + b64encode(
            b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32).decode())
        item = LXCReplacement(source=source, provider=self.provider, address="192.0.2.20",
                              node="node1", bridge="lab", storage="fast", template_storage="local",
                              vmid=112, cores=2, memory_mib=512, disk_gib=10)
        site = infrastructure((self.provider,), (), self.key, staging=(item,))
        ct = site.containers[item.name][1]
        self.assertEqual(ct.dns, (network.UBUNTU[peer][0],))
        self.assertNotIn(item.name, inventory(())["_meta"]["hostvars"])
        for changed in (replace(item, address=network.UBUNTU[source][0]),
                        replace(item, address=self.guest.address), replace(item, vmid=self.guest.vmid),
                        replace(item, source="unmanaged")):
            with self.assertRaises(ConfigurationError):
                infrastructure((self.provider,), (self.guest,), self.key, staging=(changed,))

    def test_migrated_container_requires_the_registered_interface_and_keeps_agent_identity(self):
        ct = network.FedoraLXC(address="192.0.2.7", zone="infra", vmid=114, mac="02:03:04:05:06:07", release=99)
        self.enterContext(patch.dict(network.FEDORA_LXC, {"resolver": ct}))
        self.enterContext(patch.dict(network.GROUPS, {
            "platform_lxc": ("resolver",), "svc_dns_recursive": ("resolver",), "svc_zabbix_agent": ("resolver",),
        }))
        data = inventory(())
        host = data["_meta"]["hostvars"]["resolver"]
        host.update(os_distribution="Fedora", ansible_host_key_checking=True,
                    group_names=["platform_lxc", "provider_proxmox", "infra", "svc_dns_recursive", "svc_zabbix_agent"])
        groups = {"all": ["resolver"], "default": ["resolver"]}
        target = select("resolver", {"resolver": host}, groups, ())
        self.assertEqual(target["components"], ["dns-recursive", "restored-agent"])
        self.assertNotIn("resolver", data["os_ubuntu"]["hosts"])
        for field, changed in (("lxc_mac", "02:03:04:05:06:08"), ("proxmox_vmid", 116)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                select("resolver", {"resolver": {**host, field: changed}}, groups, ())

    def test_image_only_and_physical_inventory_need_no_operator_key(self):
        uid = "92bd45a2-b69d-4a1f-8fc9-09eeafdd14f6"
        server = Physical(name="metal", address="192.0.2.15", zone="infra", uuid=uid, release=99,
                          groups=("svc_dns_recursive",), recipe=DNSRecipe(services={}, recursive=True))
        site = infrastructure((self.provider,), (server,), self.key)
        self.assertEqual(site.host("metal")[1].external_id, f"physical/{uid}")
        self.assertIsNone(site.host("metal")[1].recipe.lifecycle)
        self.assertEqual(site.providers["lab"].hosts, ())
        attrs = inventory((server,))["_meta"]["hostvars"]["metal"]
        attrs.update(group_names=["default", "infra", "platform_physical", "svc_dns_recursive"],
                     ansible_host_key_checking=True, os_distribution="Fedora")
        groups = {"all": ["metal"], "default": ["metal"]}
        self.assertEqual(select("metal", {"metal": attrs}, groups, (server,))["components"], ["dns-recursive"])
        for key, value in [("physical_uuid", "369bd7e1-ac09-49d0-b27b-cb3241ea36aa"),
                           ("fedora_release", "98"), ("ansible_host", "192.0.2.16"), ("ansible_host_key_checking", False)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                select("metal", {"metal": {**attrs, key: value}}, groups, (server,))

    def test_reservations_cannot_collide_with_other_machines_or_devices(self):
        with patch.dict(machines.DEVICES, {"switch": {"ansible_host": "192.0.2.4"}}):
            for addr in ("192.0.2.2", "192.0.2.4", "192.0.2.1", "192.0.3.1"):
                with self.subTest(addr=addr), self.assertRaises(ValueError):
                    inventory((replace(self.guest, address=addr),))

    def test_recovery_stays_separate_from_live_monitoring_and_traffic(self):
        recovery = replace(self.guest, groups=("svc_zabbix_recovery",), recipe=StandardRecipe(services={}))
        membership = ["platform_vm", *recovery.groups]
        self.assertEqual(service_components({}, membership), ["zabbix-recovery"])
        with self.assertRaises(ValueError):
            service_components({"application_services": ["app"]}, membership)
        with self.assertRaises(ValueError):
            replace(recovery, recipe=StandardRecipe(services={"web": Route("traffic")}))
        for group in ("svc_zabbix_server", "svc_zabbix_agent", "svc_gameap_daemon"):
            with self.subTest(group=group), self.assertRaises(ValueError):
                replace(recovery, groups=(*recovery.groups, group))

    def test_replacement_vm_uses_existing_agent_without_enrollment(self):
        guest = replace(self.guest, groups=("svc_zabbix_restored", "svc_yomiage"),
                        recipe=StandardRecipe(services={}))
        membership = ["platform_vm", "svc_zabbix_agent", *guest.groups]
        self.assertEqual(service_components({"application_services": ["yomiage"]}, membership),
                         ["yomiage", "applications", "restored-agent"])
        with self.assertRaises(ValueError):
            replace(guest, groups=(*guest.groups, "svc_zabbix_agent"))

    def test_restored_server_keeps_its_agent_identity(self):
        server = replace(self.guest, zone="infra", groups=("svc_zabbix_server",), recipe=StandardRecipe(services={}))
        membership = ["platform_vm", "svc_zabbix_agent", *server.groups]
        self.assertEqual(service_components({}, membership), ["zabbix-server"])
        with self.assertRaises(ValueError):
            replace(server, groups=(*server.groups, "svc_gameap_daemon"))

    def test_mysql_requires_separate_vms_with_the_database_cpu_model(self):
        database = replace(
            self.guest, template=replace(self.image, release=45), recipe=StandardRecipe(services={}),
            cpu_model="x86-64-v3", groups=("svc_mysql", "svc_zabbix_mysql", "svc_zabbix_restored"),
        )
        with self.assertRaises(ValueError):
            replace(database, cpu_model=None)
        with self.assertRaises(ValueError):
            replace(database, groups=("svc_mysql", "mysql_router_clients"))
        with self.assertRaises(ValueError):
            replace(database, groups=("svc_zabbix_mysql",))

    def test_incompatible_assignments_are_rejected_before_build(self):
        for group in ("os_ubuntu", "control_plane_nodes", "platform_lxc", "dmz", "svc_mysql", "svc_gameap_panel",
                      "svc_zabbix_agent", "svc_dns_authoritative"):
            with self.subTest(group=group), self.assertRaises(ValueError):
                replace(self.guest, groups=(*self.guest.groups, group))
        with self.assertRaises(ValueError):
            replace(self.guest, recipe=StandardRecipe(services={"game": Route("traffic")}, install_only=True))
        with self.assertRaises(ConfigurationError):
            infrastructure((), (self.guest,), self.key)
