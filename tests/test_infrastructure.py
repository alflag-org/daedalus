from base64 import b64encode
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from talos import ConfigurationError, OperationError, ProxmoxProvider, Route, Template

from inventories.default import machines, network
from inventories.default.components import Recipe
from inventories.default.hosts import inventory
from inventories.default.machines import FedoraLXC, Guest, LXCReplacement, Physical, Service, Ubuntu
from scripts.infrastructure import build_host_operations, infrastructure
from scripts.target import select


class SiteTests(TestCase):
    def setUp(self):
        self.key = Path(self.enterContext(TemporaryDirectory())) / "operator.pub"
        self.image = Template("image", 9000, "node1", "fast", "staging", 99, "1.1", "c" * 64)
        self.provider = ProxmoxProvider(alias="lab", cluster="east", url="https://east.example", templates=(self.image,))
        self.guest = Guest(
            name="worker", address="192.0.2.10", zone="infra",
            provider=self.provider, template=self.image, vmid=111, bridge="lab", cores=2, memory_mib=2048, disk_gib=10,
        )
        self.daemon = Service(
            name="daemon", members=(self.guest,),
            recipe=Recipe(components=("foundation", "gameap-daemon"), install_only=True),
        )
        self.enterContext(patch.dict(network.ZONES, {"infra": {"cidr": "192.0.2.0/24", "gateway": "192.0.2.1"}}))
        self.resolvers = Service(
            name="resolvers", recipe=Recipe(components=("foundation",)),
            members=tuple(Ubuntu(name=name, address=f"192.0.2.{i}", zone="infra", lxc=True)
                          for i, name in enumerate(network.RESOLVERS, 2)),
        )

    def test_guest_projection_matches_inventory_and_excludes_key_material(self):
        key = "ssh-ed25519 " + b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32).decode()
        self.key.write_text(key + " ops@example\n")
        site = infrastructure((self.provider,), (self.resolvers, self.daemon), self.key)
        data = inventory((self.resolvers, self.daemon))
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

    def test_shared_recipe_binds_registry_ownership_to_each_vm(self):
        self.key.write_text("ssh-ed25519 " + b64encode(
            b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32).decode())
        peer = replace(self.guest, name="peer", address="192.0.2.11", vmid=112)
        service = replace(self.daemon, members=(self.guest, peer))
        site = infrastructure((self.provider,), (self.resolvers, service), self.key)
        self.assertEqual(inventory((self.resolvers, service))["svc_gameap_daemon"]["hosts"], ["worker", "peer"])
        for server, other in ((self.guest, peer), (peer, self.guest)):
            _, target = site.host(server.name)
            with self.assertRaisesRegex(OperationError, "host differs"):
                target.recipe.lifecycle("authorize", target.external_id, other.name, other.address)

    def test_controller_reservation_is_not_a_power_target(self):
        self.key.write_text("ssh-ed25519 " + b64encode(
            b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32).decode())
        controller = replace(self.guest, name="control", vmid=112, address="192.0.2.11", controller=True)
        control = Service(name="control", recipe=Recipe(components=("foundation",)), members=(controller,))
        services = (self.resolvers, control, self.daemon)
        site = infrastructure((self.provider,), services, self.key)
        self.assertEqual(site.host("control")[1].vm.vmid, controller.vmid)
        self.assertIsNone(site.host("control")[1].recipe.lifecycle)
        self.assertEqual(inventory(services)["control_plane_nodes"]["hosts"], ["control"])
        with patch("scripts.infrastructure.SERVICES", services), patch("scripts.infrastructure.build", return_value=site):
            operations = build_host_operations()
        with self.assertRaises(ConfigurationError):
            operations.host("control")
        self.assertEqual(operations.host("worker")[1].vm.vmid, self.guest.vmid)

    def test_replacement_reserves_a_separate_address_and_uses_the_other_resolver(self):
        source, peer = self.resolvers.members
        self.enterContext(patch.dict(network.ZONES["infra"], {"vlan_id": 123}))
        self.key.write_text("ssh-ed25519 " + b64encode(
            b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32).decode())
        item = LXCReplacement(source=source.name, provider=self.provider, address="192.0.2.20",
                              node="node1", bridge="lab", storage="fast", template_storage="local",
                              vmid=112, cores=2, memory_mib=512, disk_gib=10)
        site = infrastructure((self.provider,), (self.resolvers,), self.key, staging=(item,))
        ct = site.containers[item.name][1]
        self.assertEqual(ct.dns, (peer.address,))
        self.assertNotIn(item.name, inventory((self.resolvers,))["_meta"]["hostvars"])
        for changed in (replace(item, address=source.address),
                        replace(item, address=self.guest.address), replace(item, vmid=self.guest.vmid),
                        replace(item, source="unmanaged")):
            with self.assertRaises(ConfigurationError):
                infrastructure((self.provider,), (self.resolvers, self.daemon), self.key, staging=(changed,))

    def test_migrated_container_requires_the_registered_interface_and_keeps_agent_identity(self):
        ct = FedoraLXC(name="resolver", address="192.0.2.7", zone="infra", vmid=114,
                       mac="02:03:04:05:06:07", release=99)
        dns = Service(name="dns", members=(ct,),
                      recipe=Recipe(components=("foundation", "restored-agent", "dns-recursive")))
        data = inventory((self.resolvers, dns))
        host = data["_meta"]["hostvars"]["resolver"]
        host.update(os_distribution="Fedora", ansible_host_key_checking=True,
                    group_names=["default", "platform_lxc", "provider_proxmox", "infra",
                                 "svc_dns_recursive", "svc_zabbix_agent"])
        groups = {"all": ["resolver"], "default": ["resolver"]}
        target = select("resolver", {"resolver": host}, groups, (dns,))
        self.assertEqual(target["components"], list(dns.recipe.components))
        self.assertNotIn("resolver", data["os_ubuntu"]["hosts"])
        for field, changed in (("lxc_mac", "02:03:04:05:06:08"), ("proxmox_vmid", 116),
                               ("recipe_components", ["foundation", "monitoring"])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                select("resolver", {"resolver": {**host, field: changed}}, groups, (dns,))

    def test_image_only_and_physical_inventory_need_no_operator_key(self):
        uid = "92bd45a2-b69d-4a1f-8fc9-09eeafdd14f6"
        server = Physical(name="metal", address="192.0.2.15", zone="infra", uuid=uid, release=99)
        dns = Service(name="dns", members=(server,), recipe=Recipe(components=("foundation", "dns-recursive")))
        site = infrastructure((self.provider,), (self.resolvers, dns), self.key)
        self.assertEqual(site.host("metal")[1].external_id, f"physical/{uid}")
        self.assertIsNone(site.host("metal")[1].recipe.lifecycle)
        self.assertEqual(site.providers["lab"].hosts, ())
        attrs = inventory((self.resolvers, dns))["_meta"]["hostvars"]["metal"]
        attrs.update(group_names=["default", "infra", "platform_physical", "svc_dns_recursive"],
                     ansible_host_key_checking=True, os_distribution="Fedora")
        groups = {"all": ["metal"], "default": ["metal"]}
        self.assertEqual(select("metal", {"metal": attrs}, groups, (dns,))["components"], ["foundation", "dns-recursive"])
        for key, value in [("physical_uuid", "369bd7e1-ac09-49d0-b27b-cb3241ea36aa"),
                           ("fedora_release", "98"), ("ansible_host", "192.0.2.16"), ("ansible_host_key_checking", False)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                select("metal", {"metal": {**attrs, key: value}}, groups, (dns,))

    def test_reservations_cannot_collide_with_other_machines_or_devices(self):
        with patch.dict(machines.DEVICES, {"switch": {"ansible_host": "192.0.2.4"}}):
            for addr in ("192.0.2.2", "192.0.2.4", "192.0.2.1", "192.0.3.1"):
                with self.subTest(addr=addr), self.assertRaises(ValueError):
                    guest = replace(self.guest, address=addr)
                    inventory((self.resolvers, replace(self.daemon, members=(guest,))))

    def test_operation_groups_do_not_schedule_panel_or_enrollment(self):
        recipe = Recipe(components=("foundation", "restored-agent"))
        panel = replace(self.daemon, operation_groups=("svc_gameap_panel",), recipe=recipe)
        data = inventory((self.resolvers, panel))
        self.assertEqual(data["svc_gameap_panel"]["hosts"], ["worker"])
        self.assertEqual(data["svc_zabbix_restored"]["hosts"], ["worker"])
        host = data["_meta"]["hostvars"]["worker"]
        host.update(os_distribution="Fedora", ansible_host_key_checking=True,
                    group_names=["default", "platform_vm", "provider_proxmox", "infra",
                                 "svc_gameap_panel", "svc_zabbix_agent", "svc_zabbix_restored"])
        groups = {"all": ["worker"], "default": ["worker"]}
        self.assertEqual(select("worker", {"worker": host}, groups, (panel,))["components"],
                         ["foundation", "restored-agent"])
        with self.assertRaises(ValueError):
            replace(recipe, components=(*recipe.components, "monitoring"))

    def test_monitoring_and_recovery_stay_isolated(self):
        for step in ("zabbix-server", "zabbix-recovery"):
            recipe = Recipe(components=("foundation", step))
            with self.subTest(step=step), self.assertRaises(ValueError):
                replace(self.daemon, recipe=replace(recipe, services={"web": Route("traffic")}))
            with self.subTest(step=step), self.assertRaises(ValueError):
                replace(self.daemon, recipe=replace(recipe, components=(*recipe.components, "restored-agent")))

    def test_mysql_requires_separate_vms_with_the_database_cpu_model(self):
        vm = replace(self.guest, template=replace(self.image, release=45), cpu_model="x86-64-v3")
        database = Service(
            name="db", members=(vm,), recipe=Recipe(components=("foundation", "restored-agent")),
            operation_groups=("svc_mysql", "svc_zabbix_mysql"),
        )
        with self.assertRaises(ValueError):
            replace(database, members=(vm, replace(vm, name="peer", cpu_model=None)))
        with self.assertRaises(ValueError):
            replace(database, operation_groups=("svc_mysql", "mysql_router_clients"))
        with self.assertRaises(ValueError):
            replace(database, operation_groups=("svc_zabbix_mysql",))

    def test_incompatible_assignments_are_rejected_before_build(self):
        with self.assertRaises(ValueError):
            replace(self.daemon, operation_groups=("svc_gameap_panel",))
        with self.assertRaises(ValueError):
            replace(self.daemon.recipe, services={"game": Route("traffic")})
        with self.assertRaises(ConfigurationError):
            infrastructure((), (self.resolvers, self.daemon), self.key)
