from base64 import b64encode
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from talos import BootDisk, ConfigurationError, MountPoint, OperationError, Route, Template

from inventories.default import assignments, network
from inventories.default.assignments import Assignment, OS_BASE
from inventories.default.hosts import describe, inventory
from inventories.default.machines import FedoraLXC, Guest, LXCReplacement, Physical, Ubuntu
from inventories.default.placements import Placement, container, physical, ubuntu, vm
from inventories.default.providers import PROVIDERS, Cluster, Hardware, fedora45_lxc, provider_index
from inventories.default.recipe import Recipe, assignment_targets
from inventories.default.recipes import RECIPES, members
from scripts.global_registry import Snapshot
from scripts.infrastructure import build_host_operations, host_operations, infrastructure
from scripts.target import select


class SiteTests(TestCase):
    def setUp(self):
        self.key = Path(self.enterContext(TemporaryDirectory())) / "operator.pub"
        self.image = Template("image", 9000, "node1", "fast", "staging", 99, "1.1", "c" * 64)
        self.provider = Cluster(alias="lab", cluster="east", url="https://east.example",
                                container_images=(fedora45_lxc(node="node1", storage="local"),),
                                templates=(self.image,), bridge="lab", location="east",
                                zones={"infra": {"cidr": "192.0.2.0/24", "gateway": "192.0.2.1", "vlan_id": 123}})
        self.enterContext(patch.dict(PROVIDERS, provider_index(self.provider), clear=True))
        self.guest = Guest(
            name="worker", address="192.0.2.10", zone="infra",
            provider=self.provider, template=self.image, vmid=111, cores=2, memory_mib=2048, disk_gib=10,
        )
        self.profile = vm(image=self.image.name, cores=2, memory_mib=2048, disk_gib=10)
        self.daemon = Recipe(machine=self.profile, assignments=(OS_BASE, assignments.GAMEAP_DAEMON,))
        self.resolvers = tuple(
            (Ubuntu(name=name, address=f"192.0.2.{i}", zone="infra", provider=self.provider,
                    vmid=200 + i, lxc=True), Recipe(machine=ubuntu, assignments=(OS_BASE,)))
            for i, name in enumerate(network.RESOLVERS, 2)
        )
        self.selected = (*self.resolvers, (self.guest, self.daemon))

    def write_key(self):
        key = "ssh-ed25519 " + b64encode(b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + b"x" * 32).decode()
        self.key.write_text(key + " ops@example\n")
        return key

    def test_numeric_suffix_selects_shared_profile_and_preserves_distinct_placements(self):
        with patch.dict(RECIPES, {"app-v2-worker": self.daemon}, clear=True):
            hosts = members([
                Placement("app-v2-worker02", "192.0.2.5", 122, scope="east"),
                Placement("app-v2-worker01", "192.0.2.4", 121, scope="east"),
            ], PROVIDERS)
        self.assertEqual([server for server, _ in hosts], [
            replace(self.guest, name="app-v2-worker01", address="192.0.2.4", vmid=121),
            replace(self.guest, name="app-v2-worker02", address="192.0.2.5", vmid=122),
        ])
        self.assertEqual(assignment_targets(hosts), {"gameap-daemon": ["app-v2-worker01", "app-v2-worker02"]})

    def test_same_family_uses_local_cluster_placements_and_scopes_guest_ids(self):
        self.write_key()
        image = replace(self.image, node="node2", storage="west-store")
        west = Cluster(alias="second", cluster="west", url="https://west.example",
                       templates=(image,), location="west", bridge="vnet2", tagged=False,
                       boot_disks={"west-store": BootDisk(discard=True), "fast": BootDisk(ssd=True)},
                       zones={"infra": {"cidr": "198.51.100.0/25", "gateway": "198.51.100.1", "vlan_id": 321}},
                       resolvers=network.RESOLVERS[::-1])
        east_host = Placement("worker01", "192.0.2.7", 111, scope="east")
        west_host = Placement("worker02", "198.51.100.8", 111, scope="west")
        with patch.dict(PROVIDERS, provider_index(west)), patch.dict(RECIPES, {"worker": self.daemon}):
            selected = (*self.resolvers, *members([west_host, east_host], PROVIDERS))
            site = infrastructure(PROVIDERS.values(), selected, self.key, devices={})
            east_vm = site.host(east_host.name)[1]
            west_vm = site.host(west_host.name)[1]
            self.assertEqual((east_vm.external_id, west_vm.external_id), ("east/node1/111", "west/node2/111"))
            self.assertEqual((east_vm.vm.bridge, east_vm.vm.vlan_id), ("lab", 123))
            self.assertIsNone(east_vm.vm.boot_disk)
            self.assertEqual(west_vm.vm.boot_disk, BootDisk(discard=True))
            self.assertEqual((west_vm.vm.bridge, west_vm.vm.vlan_id, west_vm.vm.template.storage),
                             ("vnet2", None, "west-store"))
            self.assertEqual((west_vm.vm.address, west_vm.vm.gateway), ("198.51.100.8/25", "198.51.100.1"))
            self.assertEqual(west_vm.vm.dns, east_vm.vm.dns[::-1])
            attrs = inventory(selected, devices={}, aliases={})["_meta"]["hostvars"][west_host.name]
            self.assertEqual((attrs["provider_alias"], attrs["network_zones"]), (west.alias, west.zones))
            self.assertEqual(attrs["network_dns_resolver_hosts"], list(west.resolvers))
            with self.assertRaisesRegex(OperationError, "slot differs"):
                west_vm.recipe.allocation("authorize", east_vm.external_id, west_host.name, west_host.address)
            with self.assertRaisesRegex(ValueError, "duplicate Proxmox ID"):
                inventory((*selected, (replace(self.guest, name="duplicate"), self.daemon)), devices={}, aliases={})
            with self.assertRaisesRegex(ValueError, "duplicate Proxmox ID"):
                inventory((*selected, (replace(self.resolvers[0][0], name="ct", address="192.0.2.11", vmid=111),
                                       Recipe(machine=ubuntu, assignments=(OS_BASE,)))), devices={}, aliases={})
            with self.assertRaisesRegex(ValueError, "unknown provider"):
                members([replace(east_host, scope="unknown")], PROVIDERS)

    def test_boot_options_follow_the_guest_storage_when_it_differs_from_the_image(self):
        self.write_key()
        provider = replace(self.provider, boot_disks={"fast": BootDisk(ssd=True), "bulk": BootDisk(discard=True)})
        profile = vm(image=self.image.name, cores=2, memory_mib=2048, disk_gib=10, root_storage="bulk")
        server = profile(Placement("worker01", "192.0.2.10", 111, scope="east"), provider)
        resolvers = [(replace(s, provider=provider), r) for s, r in self.resolvers]
        site = infrastructure([provider], [*resolvers, (server, self.daemon)], self.key, devices={})
        machine = site.host(server.name)[1].vm
        self.assertEqual((machine.storage, machine.boot_disk), ("bulk", BootDisk(discard=True)))

    def test_guest_projection_matches_inventory_and_excludes_key_material(self):
        key = self.write_key()
        site = infrastructure((self.provider,), self.selected, self.key, devices={})
        data = inventory(self.selected, devices={}, aliases={})
        attrs = data["_meta"]["hostvars"]["worker"]
        provider, target = site.host("worker")
        self.assertEqual(provider.alias, "lab")
        self.assertTrue(callable(target.recipe.allocation))
        self.assertEqual((target.address, target.vm.vmid), (attrs["ansible_host"], attrs["proxmox_vmid"]))
        self.assertEqual((target.vm.address, target.vm.gateway), ("192.0.2.10/24", "192.0.2.1"))
        self.assertEqual(target.vm.dns, ("192.0.2.2", "192.0.2.3"))
        plan = describe(self.guest, self.daemon)
        self.assertEqual(plan["vm"]["cores"], target.vm.cores)
        self.assertEqual(plan["apply"][1]["group"], "svc_gameap_daemon")
        self.assertNotIn(key, str(data))
        self.assertNotIn("worker", data["os_ubuntu"]["hosts"])

    def test_shared_recipe_binds_registry_ownership_to_each_vm(self):
        self.write_key()
        peer = replace(self.guest, name="peer", address="192.0.2.11", vmid=112)
        selected = (*self.selected, (peer, self.daemon))
        site = infrastructure((self.provider,), selected, self.key, devices={})
        self.assertEqual(inventory(selected, devices={}, aliases={})["svc_gameap_daemon"]["hosts"], ["worker", "peer"])
        for server, other in ((self.guest, peer), (peer, self.guest)):
            _, target = site.host(server.name)
            with self.assertRaisesRegex(OperationError, "host differs"):
                target.recipe.allocation("authorize", target.external_id, other.name, other.address)

    def test_colocated_services_share_one_allocation_and_limit_the_selected_steps(self):
        first = replace(assignments.DNS_RECURSIVE, name="resolver")
        second = Assignment("tunnel", ("connector",), groups=("cloudflare_ssh_targets",))
        one = FedoraLXC(name="one", address="192.0.2.5", zone="infra", provider=self.provider, vmid=111,
                        mac="02:03:04:05:06:07", release=99)
        two = replace(one, name="two", address="192.0.2.6", vmid=112, mac="02:03:04:05:06:08")
        both = Recipe(machine=container, assignments=(OS_BASE, first, second, assignments.ZABBIX_RESTORED_AGENT))
        recipes = (*self.resolvers, (one, both), (two, Recipe(machine=container, assignments=(OS_BASE, second,))))
        data = inventory(recipes, devices={}, aliases={})
        self.assertEqual(assignment_targets(recipes), {"resolver": ["one"], "tunnel": ["one", "two"]})
        self.assertEqual(data["svc_dns_recursive"]["hosts"], ["one"])
        self.assertEqual(data["svc_dns_authoritative"]["hosts"], [])
        self.assertEqual(data["svc_connector"]["hosts"], ["one", "two"])
        self.assertEqual(data["cloudflare_ssh_targets"]["hosts"], ["one", "two"])
        host = data["_meta"]["hostvars"]["one"]
        host.update(os_distribution="Fedora", ansible_host_key_checking=True,
                    group_names=["default", "platform_lxc", "provider_proxmox", "infra",
                                 "svc_dns_recursive", "svc_connector", "svc_zabbix_agent", "cloudflare_ssh_targets"])
        groups = {"all": ["one"], "default": ["one"]}
        self.assertEqual(select("one", {"one": host}, groups, recipes)["components"],
                         ["os-base", "dns-recursive", "connector", "restored-agent"])
        self.assertEqual(select("one", {"one": host}, groups, recipes, "tunnel")["components"],
                         ["os-base", "connector", "restored-agent"])
        with self.assertRaises(ValueError):
            select("one", {"one": host}, groups, recipes, "unknown")
        with self.assertRaises(ValueError):
            replace(both, assignments=(OS_BASE, first, assignments.DNS_AUTHORITATIVE))
        with self.assertRaises(ValueError):
            replace(both, assignments=(OS_BASE, first, first))
        with self.assertRaisesRegex(ValueError, "dedicated CI host"):
            replace(both, assignments=(OS_BASE, assignments.GITHUB_RUNNER, second))

    def test_controller_reservation_is_not_a_power_target(self):
        self.write_key()
        controller = replace(self.guest, name="control", vmid=112, address="192.0.2.11", controller=True)
        recipes = (*self.selected, (controller, self.daemon))
        self.assertEqual(assignment_targets(recipes), {"gameap-daemon": ["worker"]})
        site = infrastructure((self.provider,), recipes, self.key, devices={})
        self.assertEqual(site.host("control")[1].vm.vmid, controller.vmid)
        self.assertIsNone(site.host("control")[1].recipe.allocation)
        self.assertEqual(inventory(recipes, devices={}, aliases={})["control_plane_nodes"]["hosts"], ["control"])
        self.assertEqual(describe(controller, self.daemon)["apply"], [])
        operations = host_operations(site, recipes)
        with self.assertRaises(ConfigurationError):
            operations.host("control")
        self.assertEqual(operations.host("worker")[1].vm.vmid, self.guest.vmid)

    def test_guest_agent_and_swap_require_vm_placement(self):
        lxc = self.resolvers[0][0]
        for role in (assignments.QEMU_GUEST_AGENT, assignments.VM_SWAP):
            recipe = Recipe(machine=ubuntu, assignments=(role,))
            recipe.check_placement(replace(lxc, lxc=False))
            with self.subTest(role=role), self.assertRaises(ValueError):
                recipe.check_placement(lxc)

    def test_replacement_reserves_a_separate_address_and_uses_the_other_resolver(self):
        source, peer = (server for server, _ in self.resolvers)
        self.write_key()
        item = LXCReplacement(source=source.name, provider=self.provider, address="192.0.2.20",
                              storage="fast",
                              vmid=112, cores=2, memory_mib=512, disk_gib=10)
        site = infrastructure((self.provider,), self.resolvers, self.key, staging=(item,), devices={})
        ct = site.containers[item.name][1]
        self.assertEqual(ct.dns, (peer.address,))
        self.assertNotIn(item.name, inventory(self.resolvers, devices={}, aliases={})["_meta"]["hostvars"])
        for changed in (replace(item, address=source.address),
                        replace(item, address=self.guest.address), replace(item, vmid=self.guest.vmid),
                        replace(item, vmid=source.vmid), replace(item, source="unmanaged")):
            with self.assertRaises(ConfigurationError):
                infrastructure((self.provider,), self.selected, self.key, staging=(changed,), devices={})

    def test_stage_only_imported_vms_with_a_container_recipe(self):
        from inventories.default.providers import NEW_CONTAINER

        image = replace(self.provider.container_images[0], generation=NEW_CONTAINER)
        provider = replace(self.provider, container_images=(*self.provider.container_images, image))
        source = replace(self.guest, name="mysql-shared01", provider=provider)
        item = LXCReplacement(source=source.name, provider=provider, address="192.0.2.20",
                              storage="fast", vmid=112, cores=2, memory_mib=2048, disk_gib=50)
        ips = {server.name: server.address for server, _ in self.resolvers}
        key = self.write_key()
        self.assertEqual(item.allocation([source], ips, key).image, image.name)
        for unsupported in (replace(source, name="worker01"), replace(source, build_id="owned")):
            with self.assertRaises(ValueError):
                replace(item, source=unsupported.name).allocation([unsupported], ips, key)

    def test_game_container_rejects_another_guests_data_volume(self):
        mount = MountPoint(storage="fast", size_gib=50, path="/srv/gameap", volume_id="fast:vm-114-disk-1")
        node = FedoraLXC(name="game-node01", address="192.0.2.7", zone="infra", provider=self.provider,
                         vmid=114, mac="02:03:04:05:06:07", release=45, mounts=(mount,))
        recipe = Recipe(machine=container, assignments=(OS_BASE, assignments.GAMEAP_DAEMON))
        recipe.check_placement(node)
        for wrong in (replace(node, vmid=115), replace(node, mounts=()),
                      replace(node, mounts=(replace(mount, retain=False),))):
            with self.subTest(guest=wrong.vmid), self.assertRaises(ValueError):
                recipe.check_placement(wrong)

    def test_migrated_container_requires_the_registered_interface_and_keeps_agent_identity(self):
        ct = FedoraLXC(name="resolver", address="192.0.2.7", zone="infra", provider=self.provider, vmid=114,
                       mac="02:03:04:05:06:07", release=99)
        dns = Recipe(machine=container, assignments=(OS_BASE, assignments.DNS_RECURSIVE, assignments.ZABBIX_RESTORED_AGENT))
        data = inventory((*self.resolvers, (ct, dns)), devices={}, aliases={})
        host = data["_meta"]["hostvars"]["resolver"]
        host.update(os_distribution="Fedora", ansible_host_key_checking=True,
                    group_names=["default", "platform_lxc", "provider_proxmox", "infra",
                                 "svc_dns_recursive", "svc_zabbix_agent"])
        groups = {"all": ["resolver"], "default": ["resolver"]}
        target = select("resolver", {"resolver": host}, groups, ((ct, dns),))
        self.assertEqual(target["components"], list(dns.components))
        self.assertNotIn("resolver", data["os_ubuntu"]["hosts"])
        for field, changed in (("lxc_mac", "02:03:04:05:06:08"), ("proxmox_vmid", 116),
                               ("recipe_components", ["os-base", "monitoring"])):
            with self.subTest(field=field), self.assertRaises(ValueError):
                select("resolver", {"resolver": {**host, field: changed}}, groups, ((ct, dns),))

    def test_image_only_and_physical_inventory_need_no_operator_key(self):
        uid = "92bd45a2-b69d-4a1f-8fc9-09eeafdd14f6"
        rack = Hardware(alias="rack", source_scope="east", location="east", zones=self.provider.zones, hosts=())
        server = Physical(name="metal", address="192.0.2.15", zone="infra", provider=rack, uuid=uid, release=99)
        dns = Recipe(machine=physical, assignments=(OS_BASE, assignments.DNS_RECURSIVE,))
        site = infrastructure((self.provider, rack), (*self.resolvers, (server, dns)), self.key, devices={})
        self.assertEqual(site.host("metal")[1].external_id, f"rack/{uid}")
        self.assertIsNone(site.host("metal")[1].recipe.allocation)
        self.assertEqual(site.providers["lab"].hosts, ())
        attrs = inventory((*self.resolvers, (server, dns)), devices={}, aliases={})["_meta"]["hostvars"]["metal"]
        attrs.update(group_names=["default", "infra", "platform_physical", "svc_dns_recursive"],
                     ansible_host_key_checking=True, os_distribution="Fedora")
        groups = {"all": ["metal"], "default": ["metal"]}
        target = select("metal", {"metal": attrs}, groups, ((server, dns),))
        self.assertEqual(target["components"], ["os-base", "dns-recursive"])
        self.assertEqual(target["external_id"], site.host("metal")[1].external_id)
        for key, value in [("physical_uuid", "369bd7e1-ac09-49d0-b27b-cb3241ea36aa"),
                           ("fedora_release", "98"), ("ansible_host", "192.0.2.16"), ("ansible_host_key_checking", False)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                select("metal", {"metal": {**attrs, key: value}}, groups, ((server, dns),))

    def test_reservations_cannot_collide_with_other_machines_or_devices(self):
        for addr in ("192.0.2.2", "192.0.2.4", "192.0.2.1", "192.0.3.1"):
            with self.subTest(addr=addr), self.assertRaises(ValueError):
                guest = replace(self.guest, address=addr)
                inventory((*self.resolvers, (guest, self.daemon)), devices={"switch": "192.0.2.4"}, aliases={})

    def test_panel_selection_includes_the_panel_without_daemon_enrollment(self):
        panel = Recipe(machine=self.profile, assignments=(OS_BASE, assignments.GAMEAP_PANEL, assignments.ZABBIX_RESTORED_AGENT))
        self.assertEqual(panel.components_for("gameap-panel"), ("os-base", "gameap-panel", "restored-agent"))
        mixed = replace(panel, assignments=(
            OS_BASE, Assignment("worker", ("applications",)), *panel.assignments[1:], assignments.CLOUDFLARE_SSH_GROUP,
        ))
        self.assertEqual(mixed.selectors, ["worker", "gameap-panel"])
        self.assertEqual(mixed.components_for("gameap-panel"), panel.components)
        plan = describe(self.guest, mixed)
        self.assertEqual([step["component"] for step in plan["apply"]], list(mixed.components))
        self.assertEqual([item["service"] for item in plan["groups_only"]], [None])
        self.assertEqual([step["component"] for step in plan["apply"] if step["service"] is None],
                         ["os-base", "restored-agent"])
        data = inventory((*self.resolvers, (self.guest, panel)), devices={}, aliases={})
        self.assertEqual(data["svc_gameap_panel"]["hosts"], ["worker"])
        self.assertEqual(data["svc_zabbix_restored"]["hosts"], ["worker"])
        host = data["_meta"]["hostvars"]["worker"]
        host.update(os_distribution="Fedora", ansible_host_key_checking=True,
                    group_names=["default", "platform_vm", "provider_proxmox", "infra",
                                 "svc_gameap_panel", "svc_zabbix_agent", "svc_zabbix_restored"])
        groups = {"all": ["worker"], "default": ["worker"]}
        self.assertEqual(select("worker", {"worker": host}, groups, ((self.guest, panel),))["components"],
                         ["os-base", "gameap-panel", "restored-agent"])
        with self.assertRaises(ValueError):
            replace(panel, assignments=(*panel.assignments, assignments.ZABBIX_MANAGED_AGENT))

    def test_monitoring_and_recovery_stay_isolated(self):
        for service in (assignments.ZABBIX_SERVER, assignments.ZABBIX_RECOVERY):
            recipe = Recipe(machine=self.profile, assignments=(assignments.OPERATOR, OS_BASE, service))
            recipe.check_placement(self.guest)
            with self.subTest(service=service), self.assertRaises(ValueError):
                replace(recipe, routes={"web": Route("traffic")}).check_placement(self.guest)
            with self.subTest(service=service), self.assertRaises(ValueError):
                replace(recipe, assignments=(OS_BASE, service, assignments.ZABBIX_RESTORED_AGENT)).check_placement(self.guest)

    def test_vector_listeners_do_not_alias_matching_address_bits_in_different_zones(self):
        dmz = replace(self.guest, zone="dmz", address="192.0.34.10",
                      provider=replace(self.provider, zones={"dmz": {"cidr": "192.0.34.0/24"}}))
        self.assertNotEqual(assignments.vector.receiver_port(self.guest), assignments.vector.receiver_port(dmz))

    def test_log_forwarding_requires_exactly_one_receiver_per_location(self):
        receiver = replace(self.guest, name="logs", address="192.0.2.45")
        elsewhere = replace(receiver, provider=replace(self.provider, location="west"))
        members = [(elsewhere, RECIPES["log"])]
        with self.assertRaisesRegex(ValueError, "exactly one"):
            assignments.vector.collector_for(self.guest, members)
        members.append((receiver, RECIPES["log"]))
        self.assertEqual(assignments.vector.collector_for(self.guest, members), receiver)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            assignments.vector.collector_for(self.guest, members + [(self.guest, RECIPES["log"])])
        with self.assertRaisesRegex(ValueError, "without forwarding"):
            replace(RECIPES["log"], assignments=(*RECIPES["log"].assignments, assignments.VECTOR_AGENT))

    def test_registered_members_can_change_platform_independently(self):
        provider = replace(self.provider, templates=(replace(self.image, name="fedora-45-1-4", release=45),))
        left, right = members([
            Placement("mysql-shared01", "192.0.2.10", 101, "lxc", "02:00:00:00:00:01", scope="east"),
            Placement("mysql-shared02", "192.0.2.11", 102, scope="east"),
        ], provider_index(provider))
        self.assertNotIn("qemu-guest-agent", left[1].components)
        self.assertIn("qemu-guest-agent", right[1].components)
        self.assertEqual(left[1].extra_groups, right[1].extra_groups)

    def test_mysql_requires_dedicated_guests_and_checks_virtual_cpu(self):
        vm = replace(self.guest, template=replace(self.image, release=45), cpu_model="x86-64-v3")
        database = Recipe(machine=self.profile, assignments=(
            OS_BASE, assignments.SYSTEMD_RESOLVED, assignments.MYSQL_SHARED_GROUPS, assignments.ZABBIX_RESTORED_AGENT,
        ))
        database.check_placement(vm)
        with self.assertRaisesRegex(ValueError, "dedicated database"):
            replace(database, assignments=(*database.assignments, assignments.DNS_RECURSIVE)).check_placement(vm)
        with self.assertRaises(ValueError):
            database.check_placement(replace(vm, cpu_model=None))
        with self.assertRaises(ValueError):
            replace(database, assignments=(OS_BASE, assignments.MYSQL_SHARED_GROUPS, assignments.MYSQL_ROUTER_GROUP)).check_placement(vm)
        with self.assertRaises(ValueError):
            replace(database, assignments=(OS_BASE, Assignment(groups=("svc_zabbix_mysql",)),)).check_placement(vm)

    def test_incompatible_assignments_are_rejected_before_build(self):
        with self.assertRaises(ValueError):
            replace(self.daemon, assignments=(OS_BASE, assignments.GAMEAP_DAEMON, assignments.GAMEAP_PANEL)).check_placement(self.guest)
        with self.assertRaises(ConfigurationError):
            infrastructure((), self.selected, self.key, devices={})

    def test_planned_lxc_is_created_without_a_predecessor_and_only_while_planned(self):
        self.write_key()
        plan = Placement("runner03", "192.0.2.41", 119, "lxc", "02:34:56:78:90:ab", scope="east")
        selected = (*self.resolvers, *members((plan,), PROVIDERS))
        site = infrastructure((self.provider,), selected, self.key, devices={}, plans=(plan,))
        guest = host_operations(site, selected).containers[plan.name][1]
        self.assertEqual(guest.mac, plan.mac)
        self.assertEqual(guest.image, self.provider.container_images[0].name)
        self.assertEqual(guest.address, "192.0.2.41/24")
        self.assertEqual(guest.dns, tuple(r.address for r, _ in self.resolvers))
        self.assertFalse(infrastructure((self.provider,), selected, self.key, devices={}).containers)
        with self.assertRaises(ConfigurationError):
            infrastructure((self.provider,), selected, self.key, devices={}, plans=(replace(plan, vmid=120),))

    def test_power_target_uses_registration_after_plan_removal_and_rechecks_mac(self):
        provider = replace(self.provider, container_node="node1", container_images=())
        plan = Placement("runner03", "192.0.2.41", 119, "lxc", "bc:24:11:78:90:ab", scope="east")
        devices = {server.name: server.address for server, _ in self.resolvers}
        snapshot = Snapshot([plan], {"east": provider.zones}, devices, {})
        with patch.dict(PROVIDERS, provider_index(provider), clear=True), patch(
                "scripts.infrastructure.read_inventory", return_value=snapshot) as read:
            source, target = build_host_operations("status", plan.name).containers[plan.name]
            self.assertEqual((target.vmid, target.mac), (119, plan.mac))
            source.container_allocation("power", target)
            read.return_value = replace(snapshot, placements=[replace(plan, mac="bc:24:11:78:90:ac")])
            with self.assertRaises(ConfigurationError):
                source.container_allocation("power", target)
            with self.assertRaises(ConfigurationError):
                build_host_operations("delete", plan.name)
