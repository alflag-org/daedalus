"""Resolve site networks and membership and independently verify VM ownership."""

from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace
from functools import cached_property
from ipaddress import IPv4Address, IPv4Network, ip_address, ip_network
import json
import re
from uuid import UUID

import httpx
from atlas_core.secrets import load_provider
from talos import AuthenticationError, OperationError

from inventories.default.machines import GROUP_NAMES, REGISTRY_URL
from inventories.default.network import ROUTED_ZONES, network
from inventories.default.placements import STAGING, Placement
from inventories.default.providers import PROVIDERS
from inventories.default.recipes import RECIPES, legacy_family, members


CURRENT_BUILD = ContextVar("current_build", default=None)


def require(condition, message):
    if not condition:
        raise OperationError("Global Registry: " + message)


def identifier(value):
    try:
        uid = UUID(value)
        if uid.int and str(uid) == value:
            return value
    except (ValueError, TypeError, AttributeError):
        pass
    raise OperationError("Global Registry: invalid identifier")


def client():
    origin = httpx.URL(REGISTRY_URL)
    require(origin.scheme == "https" and origin.host and origin.path == "/"
            and not (origin.userinfo or origin.query or origin.fragment), "expected an HTTPS origin")
    names = ["global_registry.access_client_id", "global_registry.access_client_secret"]
    try:
        values = load_provider().get_many(names)
        token, secret = (values[key] for key in names)
        if not all(isinstance(v, str) and v.isascii() and v.isprintable() and v.strip() == v and v
                   for v in (token, secret)):
            raise ValueError
    except Exception:
        raise AuthenticationError("Global Registry credentials unavailable") from None
    return httpx.Client(
        base_url=origin.join("/api/v1/"),
        headers={"CF-Access-Client-Id": token, "CF-Access-Client-Secret": secret},
        timeout=httpx.Timeout(30, connect=10), trust_env=False, follow_redirects=False,
    )


class ReservationConflict(OperationError):
    """The reservation was rejected before any resource was assigned."""


class Registry:
    def __init__(self, session):
        self.session = session

    def request(self, method, resource, key=None, *, params=None, fields=None):
        path = resource if key is None else f"{resource}/{identifier(key)}"
        response = self.session.request(method, path, params=params, json=fields)
        if response.status_code in (401, 403) or response.is_redirect:
            raise AuthenticationError("Global Registry access denied or redirected")
        if (method == "POST" and resource == "builds" and response.status_code in (400, 409)
                and response.json().get("code") in ("reservation_conflict", "validation_error", "conflict")):
            raise ReservationConflict("reservation rejected, check family policy and resource availability")
        expected = {"GET": 200, "POST": 201, "PATCH": 200, "DELETE": 204}[method]
        require(response.status_code == expected, f"{method} {resource} failed (HTTP {response.status_code})")
        if method == "DELETE":
            return
        result = response.json()
        require(isinstance(result, dict), "invalid response")
        if fields is not None or key is not None:
            row_id = identifier(result["id"])
            require(key is None or key == row_id, "response identity changed")
            if resource != "builds":
                require(all(result[k] == v for k, v in (fields or {}).items()), "write not confirmed")
        return result

    def rows(self, resource, **filters):
        seen = set()
        total = None
        while total is None or len(seen) < total:
            page = self.request("GET", resource, params={**filters, "limit": 200, "offset": len(seen)})
            if total is None:
                total = page["total"]
            items = page["items"]
            require(type(page["total"]) is int and 0 <= total <= 1_000_000 and page["total"] == total
                    and isinstance(items, list) and len(items) <= 200 and len(seen) + len(items) <= total
                    and (items or not total), "incomplete or changing result set")
            for item in items:
                key = identifier(item["id"])
                require(key not in seen, "duplicate record during pagination")
                seen.add(key)
                yield item


def one(items):
    matches = list(items)
    require(len(matches) <= 1, "ambiguous allocation")
    return matches[0] if matches else None


@dataclass(frozen=True)
class Snapshot:
    """Normalized Registry inputs shared by Talos and every Ansible subprocess."""

    placements: list[Placement]
    zones: dict[str, dict]
    devices: dict[str, str]
    aliases: dict[str, str]

    @cached_property
    def providers(self):
        return {key: replace(provider, zones=self.zones[provider.location]) for key, provider in PROVIDERS.items()}

    @cached_property
    def members(self):
        return members(self.placements, self.providers)

    def dump(self):
        return json.dumps(asdict(self))

    @classmethod
    def load(cls, text):
        data = json.loads(text)
        return cls([Placement(**item) for item in data.pop("placements")], **data)


def is_gateway(ip, zone):
    # The site marks gateway reservations explicitly. A detached IP alone
    # could also be a VIP or a retained address after interface removal.
    return ip["description"] == f"Default gateway for {zone['name']} (VLAN {zone['vlan_id']})."


def site_networks(api, ips):
    """Join by Registry IDs. VLAN names are local to one provider location."""
    wanted = {provider.location for provider in PROVIDERS.values()}
    locations = {r["id"]: r["slug"] for r in api.rows("locations") if r["slug"] in wanted}
    require(set(locations.values()) == wanted, "missing provider location")
    sites = {slug: {} for slug in wanted}
    vlans = {}
    for row in api.rows("vlans"):
        location = locations.get(row["location_id"])
        if not location:
            continue
        name = row["name"].lower()
        require(name not in sites[location], "ambiguous VLAN name in location")
        sites[location][name] = dict(name=row["name"], vlan_id=row["vid"])
        vlans[row["id"]] = (location, name)

    prefixes = {}
    for row in api.rows("prefixes"):
        if row["vlan_id"] not in vlans or ip_network(row["cidr"]).version != 4:
            continue
        location, name = vlans[row["vlan_id"]]
        require(locations.get(row["location_id"]) == location, "prefix and VLAN locations differ")
        zone = sites[location][name]
        require("cidr" not in zone, "ambiguous IPv4 prefix on VLAN")
        zone["cidr"] = row["cidr"]
        prefixes[row["id"]] = (location, name)

    for ip in ips:
        if ip["prefix_id"] not in prefixes:
            continue
        location, name = prefixes[ip["prefix_id"]]
        zone = sites[location][name]
        if not is_gateway(ip, zone):
            continue
        subnet = IPv4Network(zone["cidr"])
        address = IPv4Address(ip["address"])
        require(ip["status"] == "assigned" and address in subnet
                and address not in (subnet.network_address, subnet.broadcast_address), "invalid gateway address")
        require("gateway" not in zone, "multiple gateways on one prefix")
        zone["gateway"] = str(address)
    for zones in sites.values():
        for name in zones.keys() & ROUTED_ZONES:
            require("gateway" in zones[name], f"missing {name} network or gateway")
    return sites, locations, prefixes


def network_devices(devices, interfaces, ips, locations, prefixes):
    """Only management addresses of switches and routers enter the monitoring group."""
    endpoints = {}
    aliases = {}
    for ip in ips:
        if ip["status"] != "assigned" or not ip["interface_id"] or ip["prefix_id"] not in prefixes:
            continue
        nic = interfaces[ip["interface_id"]]
        if not nic["device_id"]:
            continue
        device = devices[nic["device_id"]]
        location, zone = prefixes[ip["prefix_id"]]
        require(locations.get(device["location_id"]) == location, "device and prefix locations differ")
        if zone == "mgmt" and device["role"] in ("router", "switch"):
            require(device["id"] not in endpoints, "ambiguous management address")
            endpoints[device["id"]] = ip["address"]
        if ip["dns_name"] and ip["dns_name"].endswith(".access.internal"):
            require(ip["dns_name"] not in aliases, "ambiguous device DNS name")
            aliases[ip["dns_name"]] = ip["address"]
    monitored = {}
    for device in devices.values():
        if device["location_id"] not in locations or device["role"] not in ("router", "switch"):
            continue
        name = device["name"]
        require(re.fullmatch(r"[a-z][a-z0-9-]{0,62}", name) and name not in GROUP_NAMES
                and name not in monitored, "invalid or duplicate network device name")
        require(device["id"] in endpoints, "missing management address")
        monitored[name] = endpoints[device["id"]]
    return monitored, aliases


def registered(api, *, action=None, target=None):
    """Read only scoped assets. A reservation or a deletion is never an apply target."""
    interfaces = {row["id"]: row for row in api.rows("interfaces")}
    devices = {row["id"]: row for row in api.rows("devices")}
    ips = list(api.rows("ip-addresses"))
    zones, locations, prefixes = site_networks(api, ips)
    monitored, aliases = network_devices(devices, interfaces, ips, locations, prefixes)
    addresses = {}
    pending = {}
    builds = {}
    build_ips = {}
    for ip in ips:
        marker = (ip["description"] or "").split()
        if marker[:2] == ["daedalus", "build"] and ip["prefix_id"] in prefixes:
            require(len(marker) == 3, "invalid build marker")
            build_ips[identifier(marker[2])] = ip
    if build_ips or action == "images" or CURRENT_BUILD.get():
        for row in api.rows("builds"):
            if ("proxmox", row["scope"]) not in PROVIDERS:
                continue
            ip = build_ips.pop(row["id"], None)
            require(ip and row["ip_id"] == ip["id"] and row["address"] == ip["address"]
                    and row["name"] == ip["dns_name"] and row["name"] not in builds
                    and row["family"] in RECIPES and row["name"] not in GROUP_NAMES
                    and prefixes[ip["prefix_id"]] == (PROVIDERS["proxmox", row["scope"]].location,
                                                     row["spec"]["zone"]), "build differs from allocation")
            builds[row["name"]] = row
        require(not build_ips, "unidentified build address")
    bound = set()
    for row in ips:
        marker = (row["description"] or "").split()
        if (len(marker) == 3 and marker[0] == "daedalus"
                and marker[1] in ("reserved", "deleting") and ("proxmox", marker[2].split("/", 1)[0]) in PROVIDERS):
            name = row["dns_name"]
            require(name not in pending, "conflicting pending allocations")
            scope, node, vmid, *uid = marker[2].split("/")
            require(node and vmid.isdecimal(), "invalid pending allocation")
            mac = None
            if marker[1] == "deleting" and not (uid and uid[0].startswith("lxc:")):
                require(len(uid) == 1 and identifier(uid[0]), "invalid deletion")
            elif uid:
                require(len(uid) == 1 and re.fullmatch(r"lxc:[0-9a-f][26ae](?::[0-9a-f]{2}){5}", uid[0]),
                        "invalid container reservation")
                mac = uid[0].removeprefix("lxc:")
            location, zone = prefixes[row["prefix_id"]]
            require(location == PROVIDERS["proxmox", scope].location, "reservation outside provider location")
            pending[name] = (marker[1], Placement(name, row["address"], int(vmid), scope=scope, zone=zone,
                                                   kind="lxc" if mac else "qemu", mac=mac))
            continue
        if row["status"] != "assigned" or not row["interface_id"] or ip_address(row["address"]).version != 4:
            continue
        nic = interfaces.get(row["interface_id"])
        require(nic, "interface changed during inventory read")
        owner = ("proxmox", nic["virtual_machine_id"]) if nic["virtual_machine_id"] else ("smbios", nic["device_id"])
        addresses.setdefault(owner, []).append((row, nic["mac_address"]))

    placements = []
    names = set()
    for (source, scope), provider in PROVIDERS.items():
        if source == "proxmox":
            rows = api.rows("virtual-machines", source=source, source_scope=scope)
        else:
            rows = (d for d in devices.values() if d["source"] == source and d["source_scope"] == scope)
        for row in rows:
            require(row["source"] == source and row["source_scope"] == scope, "asset outside requested scope")
            name = row["name"]
            if name not in builds:
                require(not (row.get("description") or "").startswith("daedalus build "), "missing build record")
                if legacy_family(name) not in RECIPES:
                    continue
            require(name not in names, "ambiguous managed host")
            names.add(name)
            binding = one(addresses.get((source, row["id"]), ()))
            if name in builds:
                build = builds[name]
                require(source == "proxmox" and build["scope"] == scope and build["identity"]
                        and row["source_id"] == f"{build['kind']}:{build['vmid']}"
                        and binding and binding[0]["id"] == build["ip_id"] and binding[1] == build["mac"]
                        and row["id"] == build["vm_id"] and binding[0]["interface_id"] == build["interface_id"]
                        and row["host_device_id"] == build["host_device_id"],
                        "guest differs from build")
                bound.add(name)
                continue
            if name in pending:
                _, placement = pending[name]
                require(source == "proxmox" and scope == placement.scope
                        and row["source_id"] == f"{placement.kind}:{placement.vmid}" and not binding,
                        "pending allocation conflicts with a registered host")
                continue
            require(binding, "expected an assigned IPv4 address for a managed host")
            ip, mac = binding
            address = ip["address"]
            location, zone = prefixes[ip["prefix_id"]]
            require(location == provider.location, "machine outside provider location")
            if source == "smbios":
                placements.append(Placement(name, address, scope=scope, zone=zone, kind="physical",
                                            uuid=identifier(row["source_id"])))
                continue
            match = re.fullmatch(r"(qemu|lxc):([1-9][0-9]*)", row["source_id"])
            require(match, "invalid Proxmox source ID")
            kind, vmid = match.groups()
            if name == target and action == "delete" and kind == "lxc":
                node = provider.container_node
                require(node and mac and ip["description"] == f"daedalus bound {scope}/{node}/{vmid}/lxc:{mac}",
                        "missing container creation identity")
            placements.append(Placement(name, address, int(vmid), kind, mac if kind == "lxc" else None,
                                        scope=scope, zone=zone))

    for name, row in builds.items():
        require(bool(row["identity"]) == (name in bound) and name not in pending, "incomplete build binding")
        if (row["state"] == "READY" or action == "images" or
                (row["id"] == CURRENT_BUILD.get() and row["state"] != "DELETING") or
                (name == target and action in ("status", "delete", "stop"))):
            placements.append(Placement(name, row["address"], row["vmid"], row["kind"], row["mac"],
                                        scope=row["scope"], zone=row["spec"]["zone"], build=row))
    if action == "create" and target in pending:
        state, placement = pending[target]
        require(state == "reserved", "finish pending deletion before creation")
        placements.append(placement)
    elif action == "delete" and target in pending:
        # A lost response to VM deletion can leave only the detached IP as evidence.
        state, placement = pending[target]
        require(state == "deleting", "no deletion in progress")
        placements.append(placement)
    for item in STAGING:
        require(not any(ip["address"] == item.address for ip in ips), "staging address already in Registry")
    return Snapshot(placements, zones, monitored, aliases)


def read_inventory(*, action=None, target=None):
    try:
        with client() as session:
            return registered(Registry(session), action=action, target=target)
    except (httpx.HTTPError, httpx.InvalidURL, KeyError, ValueError, TypeError, AttributeError):
        raise OperationError("Global Registry inventory unavailable or invalid") from None


def asset(api, resource, name, source, *, conflict=None):
    scope = {"source": source["source"], "source_scope": source["source_scope"]}
    ids = {source["source_id"]}
    if conflict:
        ids.add(conflict)
    record = one(row for row in api.rows(resource, **scope)
                 if row["source_id"] in ids or row["name"].lower() == name.lower())
    if record:
        require(record["name"] == name and all(record[k] == v for k, v in source.items()),
                "asset identity mismatch")
    else:
        # Names can veto a new registration but never establish ownership.
        require(not any(row["name"].lower() == name.lower() for row in api.rows(resource, q=name)),
                "asset name already in use")
    return record


def slot_for(guest):
    return f"{guest.provider.cluster}/{guest.template.node}/{guest.vmid}"


class Allocation:
    """The address holds the reservation until VM and interface cleanup completes."""

    def __init__(self, api, guest):
        self.api = api
        self.guest = guest
        self.slot = slot_for(guest)
        self.container = getattr(guest, "platform", None) == "lxc"
        kind, other = ("lxc", "qemu") if self.container else ("qemu", "lxc")
        if self.container:
            self.slot += f"/lxc:{guest.mac}"
        self.node_fields = dict(source="proxmox", source_scope=guest.provider.cluster,
                                source_id=f"node:{guest.template.node}")
        self.vm_fields = dict(source="proxmox", source_scope=guest.provider.cluster, source_id=f"{kind}:{guest.vmid}")
        cidr = str(network(guest.provider.zones, guest.zone, guest.address))
        location = one(row for row in api.rows("locations") if row["slug"] == guest.provider.location)
        require(location, "missing provider location")
        self.location = location["id"]
        prefix = one(p for p in api.rows("prefixes", q=cidr)
                     if p["cidr"] == cidr and p["location_id"] == self.location)
        require(prefix, "register the inventory prefix first")
        self.prefix = prefix["id"]
        require(prefix["vlan_id"], "missing prefix VLAN")
        vlan = api.request("GET", "vlans", prefix["vlan_id"])
        require(vlan["location_id"] == self.location and vlan["name"].lower() == guest.zone
                and vlan["vid"] == guest.provider.zones[guest.zone]["vlan_id"], "prefix VLAN differs from inventory")
        self.node = asset(api, "devices", guest.template.node, self.node_fields)
        if self.node:
            require(self.node["location_id"] == self.location, "node and prefix locations differ")
        self.vm = asset(api, "virtual-machines", guest.name, self.vm_fields, conflict=f"{other}:{guest.vmid}")
        if self.container:
            for nic in api.rows("interfaces"):
                if (nic["mac_address"] or "").lower() == guest.mac:
                    require(self.vm and self.vm["id"] == nic["virtual_machine_id"] and nic["name"] == "net0",
                            "MAC address already assigned")
        self.ip = self.address_record()
        self.state, self.target = self.read_state()

    def address_record(self):
        # An interrupted clone may have a reservation but no VM yet.
        def matches(ip):
            if ip["address"] == self.guest.address or ip["dns_name"] == self.guest.name:
                return True
            marker = (ip["description"] or "").split()
            if len(marker) != 3 or marker[0] != "daedalus":
                return False
            # Proxmox shares VMIDs across all nodes in the cluster.
            parts = marker[2].split("/")
            if self.container and parts[-1] == f"lxc:{self.guest.mac}":
                return True
            return len(parts) >= 3 and parts[0] == self.guest.provider.cluster and parts[2] == str(self.guest.vmid)

        return one(ip for ip in self.api.rows("ip-addresses") if matches(ip))

    def read_state(self):
        if self.ip is None:
            require(self.vm is None, "VM has no matching reservation")
            return "absent", None
        ip = self.ip
        require(ip["address"] == self.guest.address and ip["prefix_id"] == self.prefix
                and ip["dns_name"] == self.guest.name, "address or reservation conflict")
        marker = (ip["description"] or "").split(" ")
        require(len(marker) == 3 and marker[0] == "daedalus", "unmanaged address")
        _, state, identity = marker
        if state == "reserved":
            require(identity == self.slot and ip["status"] == "reserved" and ip["interface_id"] is None,
                    "conflicting reservation")
        elif self.container:
            require(state in ("bound", "deleting") and identity == self.slot and ip["status"] == "assigned",
                    "conflicting container binding")
        else:
            slot, uid = identity.rsplit("/", 1)
            require(state in ("bound", "deleting") and slot == self.slot and identifier(uid)
                    and ip["status"] == "assigned", "invalid machine allocation")
        return state, identity

    def reserve(self):
        require(self.state in ("absent", "reserved") and not self.vm, "allocation is still in use")
        if self.ip is None:
            self.ip = self.api.request("POST", "ip-addresses", fields={
                "address": self.guest.address, "prefix_id": self.prefix, "dns_name": self.guest.name,
                "description": f"daedalus reserved {self.slot}", "status": "reserved", "interface_id": None,
            })
            self.state, self.target = self.read_state()

    def machine(self, target):
        """Check every dependent record before allowing the API's cascading VM delete."""
        guest = self.guest
        marker = f"daedalus {target} {self.ip['id']}"
        fields = dict(self.vm_fields, name=guest.name, host_device_id=self.node["id"], description=marker,
                      vcpu=guest.cores, memory_mb=guest.memory_mib, disk_mb=guest.disk_gib * 1024)
        if not self.vm:
            require(self.state == "reserved", "registered VM is missing")
            self.vm = self.api.request("POST", "virtual-machines", fields=fields)
        detail = self.api.request("GET", "virtual-machines", self.vm["id"])
        require(all(detail[k] == v for k, v in fields.items()), "VM identity, capacity or ownership changed")
        require(detail["related_page"]["has_more"] == {"interfaces": False, "ip_addresses": False}
                and detail["related_page"]["offset"] == 0
                and isinstance(detail["interfaces"], list) and isinstance(detail["ip_addresses"], list),
                "additional VM records require review")
        interface = one(detail["interfaces"])
        attached = one(detail["ip_addresses"])
        nic = dict(virtual_machine_id=self.vm["id"], name="net0", description=marker,
                   device_id=None, mac_address=guest.mac if self.container else None)
        if interface is None:
            require(self.state == "reserved" and attached is None, "missing managed interface")
            interface = self.api.request("POST", "interfaces", fields=nic)
        require(all(interface[k] == v for k, v in nic.items()), "unmanaged or changed interface")
        key = identifier(interface["id"])
        if self.state == "reserved":
            require(attached is None, "interface already has an address")
        else:
            require(key == self.ip["interface_id"] and attached == self.ip, "VM address linkage changed")
        return key

    def bind(self, target):
        if self.state == "absent":
            # Talos verifies existing guests and invokes bind without a clone step.
            self.reserve()
        require(self.state == "reserved" or (self.state == "bound" and self.target == target),
                "unexpected UUID or unfinished deletion")
        if self.node is None:
            require(not self.vm and self.state == "reserved", "missing hypervisor")
            self.node = self.api.request("POST", "devices", fields=dict(
                self.node_fields, name=self.guest.template.node, location_id=self.location, role="hypervisor"))
        nic = self.machine(target)
        if self.state == "reserved":
            self.update(status="assigned", interface_id=nic, description=f"daedalus bound {target}")

    def update(self, **changes):
        require(self.api.request("GET", "ip-addresses", self.ip["id"]) == self.ip,
                "reservation changed before update")
        row = self.api.request("PATCH", "ip-addresses", self.ip["id"], fields=changes)
        for field in ("address", "prefix_id", "dns_name", "interface_id", "status", "description"):
            require(row[field] == changes.get(field, self.ip[field]), "allocation changed during write")
        self.ip = row
        self.state, self.target = self.read_state()

    def deletion(self, action, target, before_release):
        if self.state == "absent" and action == "authorize":
            return dict(target=None, address=self.guest.address, state="absent")
        require(self.state in ("bound", "deleting"), "no bound allocation")
        require(action == "authorize" or target == self.target, "machine changed before cleanup")
        if self.vm:
            require(self.node, "missing hypervisor")
            self.machine(self.target)
        else:
            require(self.state == "deleting" and self.ip["interface_id"] is None and action != "begin-delete",
                    "unexpected missing VM")
        if action == "begin-delete" and self.state == "bound":
            self.update(description=f"daedalus deleting {self.target}")
        if action == "release":
            require(self.state == "deleting", "deletion has not started")
            if self.vm:
                self.api.request("DELETE", "virtual-machines", self.vm["id"])
            # The deleting marker excludes this VM from ordinary inventory.
            # Keep the IP reserved until dependent mappings have been withdrawn.
            # A failed callback is retried by the same verified delete operation.
            for cleanup in before_release:
                cleanup(self.guest)
            # Registry detaches the address when it removes the VM and its net0.
            current = self.api.request("GET", "ip-addresses", self.ip["id"])
            expected = dict(self.ip, interface_id=None, updated_at=current["updated_at"])
            require(current == expected, "address changed or still attached")
            self.api.request("DELETE", "ip-addresses", self.ip["id"])
            require(self.address_record() is None, "address release not confirmed")
            self.state = "released"
        return dict(target=self.target, address=self.guest.address, state=self.state)


def container_policy(planned, action, ct, *, cleanups=None):
    """Check the exact allocation again after Proxmox has verified the running container."""
    try:
        guest = planned[ct.name]
        require((ct.vmid, ct.node, ct.mac, ct.address.split("/")[0], ct.image)
                == (guest.vmid, guest.template.node, guest.mac, guest.address, guest.template.name),
                "container differs from plan")
        with client() as session:
            allocation = Allocation(Registry(session), guest)
            if action == "reserve":
                return allocation.reserve()
            if action in ("authorize", "begin-delete", "release"):
                require(allocation.state in ("bound", "deleting"), "missing container ownership")
                callbacks = cleanups[ct.name] if cleanups is not None else ()
                return allocation.deletion(action, allocation.slot, callbacks)["state"]
            require(allocation.state in ("reserved", "bound"), "missing container reservation")
            if action == "resume":
                if allocation.state == "bound":
                    require(allocation.node and allocation.vm, "incomplete container binding")
                    allocation.machine(allocation.slot)
                return
            require(action == "bind", "unknown container action")
            allocation.bind(allocation.slot)
    except (httpx.HTTPError, httpx.InvalidURL, KeyError, ValueError, TypeError, AttributeError):
        raise OperationError("Global Registry request or record invalid, check container allocation") from None


def allocation_policy(guest, action, target, host, address, *, before_release=()):
    """Talos calls this hook only for a selected VM, after taking the site lock."""
    try:
        require((host, address) == (guest.name, guest.address), "host differs from inventory")
        slot = slot_for(guest)
        if action in ("reserve", "authorize"):
            require(target == slot, "slot differs from inventory")
        else:
            require(action in ("bind", "begin-delete", "release"), "unknown action")
            owner, uid = target.rsplit("/", 1)
            require(owner == slot and identifier(uid), "machine differs from inventory")
        with client() as session:
            allocation = Allocation(Registry(session), guest)
            if action == "reserve":
                return allocation.reserve()
            if action == "bind":
                return allocation.bind(target)
            return allocation.deletion(action, target, before_release)
    except (httpx.HTTPError, httpx.InvalidURL, KeyError, ValueError, TypeError, AttributeError):
        raise OperationError("Global Registry request or record invalid, check allocation before retrying") from None
