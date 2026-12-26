"""Registry network projection, scoped membership and VM ownership."""

import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import httpx
from talos import AuthenticationError, OperationError

from inventories.default.placements import Placement
from inventories.default.providers import Cluster, Hardware, provider_index
from scripts import global_registry as registry


class RegistryTests(TestCase):
    def setUp(self):
        self.guest = SimpleNamespace(
            name="worker", address="192.0.2.14", zone="infra", cores=2, memory_mib=2048, disk_gib=10,
            provider=Cluster(alias="first", cluster="lab", location="lab", url="https://lab.example", bridge="vmbr0",
                             zones={"infra": {"cidr": "192.0.2.0/24", "gateway": "192.0.2.1", "vlan_id": 123}}),
            template=SimpleNamespace(node="node"), vmid=111,
        )
        self.enterContext(patch.dict(registry.PROVIDERS, provider_index(self.guest.provider), clear=True))
        self.slot = "lab/node/111"
        self.target = f"{self.slot}/{uuid4()}"
        self.location, self.vlan, self.prefix = (str(uuid4()) for _ in range(3))
        self.gateway = dict(id=str(uuid4()), status="assigned", interface_id=None, prefix_id=self.prefix,
                            address="192.0.2.1", dns_name=None, description="Default gateway for INFRA (VLAN 123).")
        self.records = {
            "locations": [dict(id=self.location, slug="lab")],
            "vlans": [dict(id=self.vlan, location_id=self.location, name="INFRA", vid=123)],
            "prefixes": [dict(id=self.prefix, cidr="192.0.2.0/24", location_id=self.location, vlan_id=self.vlan)],
            "devices": [], "virtual-machines": [], "interfaces": [], "ip-addresses": [self.gateway],
        }
        self.writes = []
        self.lose_reply = None
        self.enterContext(patch.object(registry, "client", lambda: httpx.Client(
            base_url="https://registry.example/api/v1/", transport=httpx.MockTransport(self.handle))))

    def call(self, action, target=None):
        if target is None:
            target = self.slot if action in ("reserve", "authorize") else self.target
        return registry.allocation_policy(self.guest, action, target, self.guest.name, self.guest.address)

    def handle(self, request):
        resource, _, key = request.url.path.removeprefix("/api/v1/").partition("/")
        rows = self.records[resource]
        if request.method == "GET" and not key:
            for field in ("source", "source_scope"):
                if field in request.url.params:
                    rows = [row for row in rows if row.get(field) == request.url.params[field]]
            return httpx.Response(200, json={"items": rows, "total": len(rows)})
        if key:
            row, = (item for item in rows if item["id"] == key)
        if request.method == "GET":
            if resource == "virtual-machines":
                row = dict(row, interfaces=self.records["interfaces"],
                           ip_addresses=[ip for ip in self.records["ip-addresses"] if ip["interface_id"]],
                           related_page=dict(offset=0, has_more=dict(interfaces=False, ip_addresses=False)))
            return httpx.Response(200, json=row)
        self.writes.append((request.method, resource))
        if request.method == "DELETE":
            rows.remove(row)
            if resource == "virtual-machines":
                self.records["interfaces"].clear()
                self.records["ip-addresses"][-1]["interface_id"] = None
            result = httpx.Response(204)
        else:
            if request.method == "POST":
                row = dict(id=str(uuid4()), updated_at="initial")
                rows.append(row)
            row.update(json.loads(request.content))
            result = httpx.Response(201 if request.method == "POST" else 200, json=row)
        if self.writes[-1] == self.lose_reply:
            raise httpx.ReadTimeout("private transport detail")
        return result

    def test_gateway_is_explicit_and_scoped_to_its_network(self):
        self.gateway["address"] = "192.0.2.254"
        self.records["ip-addresses"].append(dict(self.gateway, id=str(uuid4()), address="192.0.2.1",
                                                 description="VIP"))
        other = str(uuid4())
        self.records["vlans"].append(dict(id=str(uuid4()), location_id=other, name="INFRA", vid=456))
        data = registry.Snapshot.load(registry.read_inventory().dump())
        zones = data.providers["proxmox", "lab"].zones
        self.assertEqual((zones["infra"]["gateway"], zones["infra"]["vlan_id"]), ("192.0.2.254", 123))
        self.records["ip-addresses"][1]["description"] = self.gateway["description"]
        with self.assertRaisesRegex(OperationError, "multiple gateways"):
            registry.read_inventory()
        self.records["ip-addresses"].clear()
        with self.assertRaisesRegex(OperationError, "missing infra"):
            registry.read_inventory()
        self.assertFalse(self.writes)

    def test_management_and_dns_addresses_follow_assigned_device_interfaces(self):
        vlan, prefix, device, nic = (str(uuid4()) for _ in range(4))
        self.records["vlans"].append(dict(id=vlan, location_id=self.location, name="MGMT", vid=321))
        self.records["prefixes"].append(dict(id=prefix, location_id=self.location, vlan_id=vlan, cidr="198.51.100.0/24"))
        self.records["devices"].append(dict(id=device, name="edge", location_id=self.location, role="switch"))
        self.records["interfaces"].append(dict(id=nic, device_id=device, virtual_machine_id=None, mac_address=None))
        ip = dict(id=str(uuid4()), status="assigned", prefix_id=prefix, address="198.51.100.7",
                  interface_id=nic, dns_name="edge.access.internal", description=None)
        self.records["ip-addresses"].extend([
            ip, dict(self.gateway, id=str(uuid4()), prefix_id=prefix, address="198.51.100.1",
                     description="Default gateway for MGMT (VLAN 321)."),
            dict(ip, id=str(uuid4()), prefix_id=self.prefix, address="192.0.2.7", dns_name=None),
        ])
        data = registry.read_inventory()
        self.assertEqual(data.devices, {"edge": ip["address"]})
        self.assertEqual(data.aliases, {"edge.access.internal": ip["address"]})
        ip["status"] = "reserved"
        with self.assertRaisesRegex(OperationError, "missing management address"):
            registry.read_inventory()
        self.assertFalse(self.writes)

    def test_network_drift_stops_allocation_before_reservation(self):
        for change in ({"vlan_id": None}, {"location_id": str(uuid4())}):
            with self.subTest(change=change), patch.dict(self.records["prefixes"][0], change):
                with self.assertRaises(OperationError):
                    self.call("reserve")
        self.records["vlans"][0]["vid"] += 1
        with self.assertRaisesRegex(OperationError, "prefix VLAN differs"):
            self.call("reserve")
        self.assertFalse(self.writes)

    def test_legacy_reservation_is_visible_only_to_create_until_binding_then_only_to_delete_during_cleanup(self):
        self.guest.name = "worker01"
        planned = Placement("worker01", self.guest.address, self.guest.vmid, scope="lab")
        with patch.dict(registry.RECIPES, {"worker": object()}):
            self.assertEqual(registry.read_inventory().placements, [])
            self.assertEqual(registry.read_inventory(action="create", target="worker02").placements, [])
            self.assertEqual(registry.read_inventory(action="in", target="worker01").placements, [])
            self.assertEqual(registry.read_inventory(action="create", target="worker01").placements, [])
            self.call("reserve")
            self.lose_reply = ("POST", "interfaces")
            with self.assertRaises(OperationError):
                self.call("bind")
            self.assertEqual(registry.read_inventory().placements, [])
            self.assertEqual(registry.read_inventory(action="create", target="worker01").placements, [planned])
            self.call("bind")
            self.assertEqual(registry.read_inventory().placements, [planned])
            self.call("begin-delete")
            with self.assertRaises(OperationError):
                registry.read_inventory(action="create", target="worker01")
            self.lose_reply = ("DELETE", "virtual-machines")
            with self.assertRaises(OperationError):
                self.call("release")
            self.assertEqual(registry.read_inventory().placements, [])
            self.assertEqual(registry.read_inventory(action="delete", target="worker01").placements, [planned])
            self.call("release")
            self.assertEqual(registry.read_inventory().placements, [])

    def test_registry_selects_scoped_guests_by_linked_interface_and_fails_on_ambiguous_addresses(self):
        self.records["vlans"][0]["name"] = "DMZ"
        self.gateway["description"] = "Default gateway for DMZ (VLAN 123)."
        guest = dict(id=str(uuid4()), name="edge-dns02", source="proxmox", source_scope="lab", source_id="lxc:128")
        self.records["virtual-machines"] = [
            guest, dict(guest, id=str(uuid4()), name="edge-dns02-next"),
            dict(guest, id=str(uuid4()), name="edge-dns"),
            dict(guest, id=str(uuid4()), source_scope="another"),
        ]
        nic = dict(id=str(uuid4()), virtual_machine_id=guest["id"], device_id=None, mac_address="02:03:04:05:06:07")
        self.records["interfaces"].append(nic)
        ip = dict(id=str(uuid4()), address="192.0.2.42", prefix_id=self.prefix, dns_name=None,
                  status="assigned", interface_id=nic["id"], description=None)
        self.records["ip-addresses"].append(ip)
        with patch.dict(registry.RECIPES, {"edge-dns": object()}):
            self.assertEqual(registry.read_inventory().placements, [
                Placement("edge-dns02", ip["address"], 128, "lxc", nic["mac_address"], scope="lab", zone="dmz"),
            ])
            with self.assertRaisesRegex(OperationError, "missing container creation identity"):
                registry.read_inventory(action="delete", target=guest["name"])
            self.records["ip-addresses"].append(dict(ip, id=str(uuid4()), address="192.0.2.43"))
            with self.assertRaises(OperationError):
                registry.read_inventory()
        self.assertEqual(self.writes, [])

    def test_registry_keeps_same_vmid_and_physical_owners_separate_across_scopes(self):
        second = Cluster(alias="second", cluster="west", location="lab", url="https://west.example", bridge="vmbr1")
        rack = Hardware(alias="rack", source_scope="lab", location="lab", hosts=())
        uid = str(uuid4())
        for i, (source, scope, identity) in enumerate((
            ("proxmox", "lab", "qemu:111"), ("proxmox", "west", "qemu:111"), ("smbios", "lab", uid),
        ), 1):
            machine, nic = str(uuid4()), str(uuid4())
            vm = source == "proxmox"
            self.records["virtual-machines" if vm else "devices"].append(
                dict(id=machine, name=f"worker0{i}", location_id=self.location, role="server",
                     source=source, source_scope=scope, source_id=identity))
            self.records["interfaces"].append(dict(id=nic, virtual_machine_id=machine if vm else None,
                                                   device_id=None if vm else machine, mac_address=None))
            self.records["ip-addresses"].append(dict(id=str(uuid4()), address=f"192.0.2.{i+10}",
                                                      prefix_id=self.prefix, dns_name=None, status="assigned", interface_id=nic, description=None))
        with patch.dict(registry.PROVIDERS, provider_index(second, rack)), patch.dict(
            registry.RECIPES, {"worker": object()}
        ):
            east, west, physical = registry.read_inventory().placements
            self.assertEqual((east.vmid, west.vmid), (111, 111))
            self.assertEqual([p.provider(registry.PROVIDERS).alias for p in (east, west, physical)], ["first", "second", "rack"])
            self.assertEqual(physical.uuid, uid)
            self.records["virtual-machines"][1]["name"] = east.name
            with self.assertRaisesRegex(OperationError, "ambiguous managed host"):
                registry.read_inventory()
        self.assertEqual(self.writes, [])

    def test_pending_slot_cannot_move_to_another_cluster(self):
        second = Cluster(alias="second", cluster="west", location="lab", url="https://west.example", bridge="vmbr1")
        self.guest.name = "worker01"
        self.call("reserve")
        with patch.dict(registry.PROVIDERS, provider_index(second)), patch.dict(
            registry.RECIPES, {"worker": object()}
        ):
            selected, = registry.read_inventory(action="create", target=self.guest.name).placements
            self.assertEqual(selected.scope, "lab")
            self.records["virtual-machines"].append(dict(id=str(uuid4()), name=self.guest.name, source="proxmox",
                                                         source_scope="west", source_id="qemu:111"))
            with self.assertRaisesRegex(OperationError, "pending allocation conflicts"):
                registry.read_inventory()

    def test_retry_after_lost_interface_response_reuses_verified_records(self):
        self.call("reserve")
        self.call("reserve")
        self.assertEqual(self.writes, [("POST", "ip-addresses")])
        self.assertEqual(self.records["ip-addresses"][-1]["status"], "reserved")
        self.lose_reply = ("POST", "interfaces")
        with self.assertRaises(OperationError) as failure:
            self.call("bind")
        self.assertNotIn("private transport detail", str(failure.exception))
        with self.assertRaises(OperationError):
            self.call("bind", f"{self.slot}/{uuid4()}")
        self.call("bind")
        self.call("bind")
        self.assertEqual(self.writes[1:], [("POST", "devices"), ("POST", "virtual-machines"),
                                           ("POST", "interfaces"), ("PATCH", "ip-addresses")])
        self.assertEqual(self.call("authorize"), dict(state="bound", target=self.target, address=self.guest.address))

    def test_verified_existing_vm_can_bind_but_cannot_replace_an_incarnation(self):
        self.call("bind")
        self.writes.clear()
        for action in ("reserve", "bind", "begin-delete", "release"):
            with self.subTest(action=action), self.assertRaises(OperationError):
                self.call(action, f"{self.slot}/{uuid4()}" if action in ("bind", "begin-delete") else None)
        self.records["interfaces"].append(dict(id=str(uuid4()), name="operator"))
        with self.assertRaises(OperationError):
            self.call("authorize")
        self.assertEqual(self.writes, [])

    def test_cleanup_after_lost_delete_response_leaves_address_reserved_until_retry(self):
        self.call("bind")
        self.assertEqual(self.call("begin-delete")["state"], "deleting")
        self.lose_reply = ("DELETE", "virtual-machines")
        with self.assertRaises(OperationError):
            self.call("release")
        self.writes.clear()
        self.assertEqual(self.call("authorize")["state"], "deleting")
        for action in ("reserve", "bind"):
            with self.assertRaises(OperationError):
                self.call(action)
        self.assertEqual(self.call("release"), dict(state="released", target=self.target, address=self.guest.address))
        self.assertEqual(self.writes, [("DELETE", "ip-addresses")])
        self.assertEqual(self.call("authorize")["state"], "absent")
        self.call("reserve")

    def test_failed_sender_cleanup_keeps_the_verified_address_reserved_until_retry(self):
        self.call("bind")
        self.call("begin-delete")
        calls = []

        def withdraw(guest):
            calls.append(guest.address)
            if len(calls) == 1:
                raise OperationError("receiver unavailable")

        def release():
            return registry.allocation_policy(
                self.guest, "release", self.target, self.guest.name, self.guest.address, before_release=(withdraw,),
            )

        with self.assertRaisesRegex(OperationError, "receiver unavailable"):
            release()
        self.assertEqual(self.call("authorize")["state"], "deleting")
        self.assertEqual(release()["state"], "released")
        self.assertEqual(calls, [self.guest.address] * 2)

    def test_unmanaged_address_and_other_node_reservation_are_never_adopted(self):
        self.call("reserve")
        ip = self.records["ip-addresses"][-1]
        self.writes.clear()
        ip["description"] = "operator notes"
        with self.assertRaises(OperationError):
            self.call("bind")
        ip.update(description="daedalus reserved lab/other/111", address="192.0.2.20", dns_name="different")
        with self.assertRaises(OperationError):
            self.call("reserve")
        self.assertFalse(self.writes)

    def test_drift_during_removal_keeps_all_remaining_records(self):
        self.call("bind")
        self.call("begin-delete")
        self.writes.clear()
        self.records["virtual-machines"][0]["description"] = "operator notes"
        with self.assertRaises(OperationError):
            self.call("release")
        self.assertFalse(self.writes)

    def test_container_requires_matching_reservation_and_recovers_a_partial_bind(self):
        mac = "02:10:20:30:40:50"
        self.guest.name = "runner03"
        self.guest.platform = "lxc"
        self.guest.mac = mac
        self.guest.template.name = "image"
        planned = Placement("runner03", self.guest.address, 111, "lxc", mac, scope="lab")
        ct = SimpleNamespace(name=planned.name, address=planned.address + "/24", vmid=111,
                             node="node", mac=mac, image="image")

        def apply(action):
            return registry.container_policy({ct.name: self.guest}, action, ct)

        with self.assertRaisesRegex(OperationError, "missing container reservation"):
            apply("resume")
        self.records["interfaces"].append(dict(id=str(uuid4()), virtual_machine_id=None, mac_address=mac))
        with self.assertRaisesRegex(OperationError, "MAC address already assigned"):
            apply("reserve")
        self.assertFalse(self.writes)
        self.records["interfaces"].clear()
        apply("reserve")
        self.assertEqual(registry.read_inventory().placements, [])
        self.assertEqual(registry.read_inventory(action="create", target=ct.name).placements, [planned])
        self.lose_reply = ("POST", "interfaces")
        with self.assertRaises(OperationError):
            apply("bind")
        self.assertEqual(registry.read_inventory().placements, [])
        self.assertEqual(registry.read_inventory(action="create", target=ct.name).placements, [planned])
        apply("resume")
        apply("bind")
        self.assertEqual(self.records["virtual-machines"][0]["source_id"], "lxc:111")
        self.assertEqual(self.records["interfaces"][0]["mac_address"], mac)
        self.assertEqual(registry.read_inventory().placements, [planned])
        self.writes.clear()
        apply("resume")
        apply("bind")
        self.records["interfaces"][0]["mac_address"] = "02:99:20:30:40:50"
        with self.assertRaises(OperationError):
            apply("resume")
        self.assertFalse(self.writes)
        with self.assertRaises(OperationError):
            apply("authorize")
        self.records["interfaces"][0]["mac_address"] = mac
        self.assertEqual(apply("authorize"), "bound")
        self.assertEqual(apply("begin-delete"), "deleting")
        self.assertFalse(registry.read_inventory().placements)
        self.assertEqual(registry.read_inventory(action="delete", target=ct.name).placements, [planned])
        with self.assertRaises(OperationError):
            apply("resume")
        self.lose_reply = ("DELETE", "virtual-machines")
        with self.assertRaises(OperationError):
            apply("release")
        self.assertEqual(apply("authorize"), "deleting")
        self.assertEqual(registry.read_inventory(action="delete", target=ct.name).placements, [planned])
        self.assertEqual(apply("release"), "released")
        self.assertEqual(self.records["ip-addresses"], [self.gateway])

    def test_new_build_registration_is_private_until_ready_and_deletion_hides_it(self):
        uid, guest, nic, ip, node = (str(uuid4()) for _ in range(5))
        row = dict(id=uid, name="check-lxc01", family="check-lxc", scope="lab", node="pve",
                   identity="lab/pve/110/lxc:02:01:02:03:04:05", address="192.0.2.44", kind="lxc",
                   mac="02:01:02:03:04:05", vmid=110, spec={"zone": "infra"}, ip_id=ip,
                   vm_id=guest, host_device_id=node, interface_id=nic, state="CONFIGURING")
        self.records["builds"] = [row]
        self.records["virtual-machines"].append(dict(id=guest, name=row["name"], host_device_id=node,
                                                     source="proxmox", source_scope="lab", source_id="lxc:110"))
        self.records["interfaces"].append(dict(id=nic, virtual_machine_id=guest, device_id=None, mac_address=row["mac"]))
        self.records["ip-addresses"].append(dict(id=ip, prefix_id=self.prefix, status="assigned",
                                                  interface_id=nic, address=row["address"], dns_name=row["name"],
                                                  description=f"daedalus build {uid}"))
        self.assertFalse(registry.read_inventory().placements)
        token = registry.CURRENT_BUILD.set(uid)
        try:
            self.assertEqual(registry.read_inventory().placements[0].name, row["name"])
        finally:
            registry.CURRENT_BUILD.reset(token)
        row["state"] = "READY"
        self.assertEqual(registry.read_inventory().placements[0].build["id"], uid)
        row["state"] = "DELETING"
        self.assertFalse(registry.read_inventory().placements)
        self.records["interfaces"][0]["mac_address"] = "02:00:11:22:33:44"
        with self.assertRaisesRegex(OperationError, "differs from build"):
            registry.read_inventory()


class TransportTests(TestCase):
    def test_duplicated_page_does_not_hide_a_conflict(self):
        row = dict(id=str(uuid4()))
        transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"items": [row], "total": 2}))
        with httpx.Client(base_url="https://registry.example/", transport=transport) as client:
            with self.assertRaises(OperationError):
                list(registry.Registry(client).rows("devices"))

    def test_credentials_are_not_sent_to_http_or_a_redirect(self):
        with patch.object(registry, "load_provider") as load:
            with patch.object(registry, "REGISTRY_URL", "http://registry.example"), self.assertRaises(OperationError):
                registry.client()
            load.assert_not_called()
            load.return_value.get_many.side_effect = lambda names: dict(zip(names, ("fixture", "private"), strict=True))
            requests = []

            def redirect(request, **kwargs):
                requests.append(request)
                return httpx.Response(302, headers={"Location": "https://other.example/"}, content=b"private")

            with registry.client() as session, patch.object(httpx.HTTPTransport, "handle_request", side_effect=redirect):
                with self.assertRaises(AuthenticationError) as failure:
                    list(registry.Registry(session).rows("devices"))
            self.assertNotIn("private", str(failure.exception))
            self.assertEqual(len(requests), 1)
            self.assertEqual(requests[0].headers["CF-Access-Client-Secret"], "private")
