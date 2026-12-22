"""Read site membership and independently verify VM allocation evidence."""

from ipaddress import ip_address
import re
from uuid import UUID

import httpx
from atlas_core.secrets import load_provider
from talos import AuthenticationError, OperationError

from inventories.default.machines import REGISTRY_URL
from inventories.default.network import network
from inventories.default.placements import PLANNED, Placement
from inventories.default.providers import PROVIDERS
from inventories.default.recipes import RECIPES, family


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


class Registry:
    def __init__(self, session):
        self.session = session

    def request(self, method, resource, key=None, *, params=None, fields=None):
        path = resource if key is None else f"{resource}/{identifier(key)}"
        response = self.session.request(method, path, params=params, json=fields)
        if response.status_code in (401, 403) or response.is_redirect:
            raise AuthenticationError("Global Registry access denied or redirected")
        expected = {"GET": 200, "POST": 201, "PATCH": 200, "DELETE": 204}[method]
        require(response.status_code == expected, f"{method} {resource} failed (HTTP {response.status_code})")
        if method == "DELETE":
            return
        result = response.json()
        require(isinstance(result, dict), "invalid response")
        if fields is not None or key is not None:
            row_id = identifier(result["id"])
            require(key is None or key == row_id, "response identity changed")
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


def registered(api, *, action=None, target=None):
    """Read only scoped assets. A reservation or a deletion is never an apply target."""
    interfaces = {row["id"]: row for row in api.rows("interfaces")}
    addresses = {}
    pending = {}
    for row in api.rows("ip-addresses"):
        marker = (row["description"] or "").split()
        if (len(marker) == 3 and marker[0] == "daedalus"
                and marker[1] in ("reserved", "deleting") and ("proxmox", marker[2].split("/", 1)[0]) in PROVIDERS):
            name = row["dns_name"]
            require(name not in pending, "conflicting pending allocations")
            scope, node, vmid, *uid = marker[2].split("/")
            require(node and vmid.isdecimal() and len(uid) == (1 if marker[1] == "deleting" else 0),
                    "invalid pending allocation")
            if uid:
                identifier(uid[0])
            pending[name] = (marker[1], Placement(name, row["address"], int(vmid), scope=scope))
            continue
        if row["status"] != "assigned" or not row["interface_id"] or ip_address(row["address"]).version != 4:
            continue
        nic = interfaces.get(row["interface_id"])
        require(nic, "interface changed during inventory read")
        owner = ("proxmox", nic["virtual_machine_id"]) if nic["virtual_machine_id"] else ("smbios", nic["device_id"])
        addresses.setdefault(owner, []).append((row["address"], nic["mac_address"]))

    placements = []
    names = set()
    for source, scope in PROVIDERS:
        resource = "virtual-machines" if source == "proxmox" else "devices"
        for row in api.rows(resource, source=source, source_scope=scope):
            require(row["source"] == source and row["source_scope"] == scope, "asset outside requested scope")
            name = row["name"]
            if family(name) not in RECIPES:
                continue
            require(name not in names, "ambiguous managed host")
            names.add(name)
            binding = one(addresses.get((source, row["id"]), ()))
            if name in pending:
                _, placement = pending[name]
                require(source == "proxmox" and scope == placement.scope
                        and row["source_id"] == f"qemu:{placement.vmid}" and not binding,
                        "pending allocation conflicts with a registered host")
                continue
            require(binding, "expected an assigned IPv4 address for a managed host")
            address, mac = binding
            if source == "smbios":
                placements.append(Placement(name, address, scope=scope, kind="physical", uuid=identifier(row["source_id"])))
                continue
            match = re.fullmatch(r"(qemu|lxc):([1-9][0-9]*)", row["source_id"])
            require(match, "invalid Proxmox source ID")
            kind, vmid = match.groups()
            placements.append(Placement(name, address, int(vmid), kind, mac if kind == "lxc" else None, scope=scope))

    if action == "create":
        if target in pending:
            require(pending[target][0] == "reserved", "finish pending deletion before creation")
        planned = one(item for item in PLANNED if item.name == target)
        existing = one(item for item in placements if item.name == target)
        if planned:
            if target in pending:
                require(planned == pending[target][1], "planned VM differs from reservation")
            require(planned.kind == "qemu" and ("proxmox", planned.scope) in PROVIDERS
                    and (not existing or existing == planned),
                    "planned VM differs from Registry")
            if not existing:
                placements.append(planned)
    elif action == "delete" and target in pending:
        # A lost response to VM deletion can leave only the detached IP as evidence.
        state, placement = pending[target]
        require(state == "deleting", "no deletion in progress")
        placements.append(placement)
    return placements


def read_placements(*, action=None, target=None):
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
        self.node_fields = dict(source="proxmox", source_scope=guest.provider.cluster,
                                source_id=f"node:{guest.template.node}")
        self.vm_fields = dict(source="proxmox", source_scope=guest.provider.cluster, source_id=f"qemu:{guest.vmid}")
        cidr = str(network(guest.provider.zones, guest.zone, guest.address))
        prefix = one(p for p in api.rows("prefixes", q=cidr) if p["cidr"] == cidr)
        require(prefix, "register the inventory prefix first")
        self.prefix = prefix["id"]
        self.location = identifier(prefix["location_id"])
        if prefix["vlan_id"] is not None:
            vlan = api.request("GET", "vlans", identifier(prefix["vlan_id"]))
            require(vlan["location_id"] == self.location and vlan["vid"] == guest.provider.zones[guest.zone]["vlan_id"],
                    "prefix VLAN differs from inventory")
        self.node = asset(api, "devices", guest.template.node, self.node_fields)
        if self.node:
            require(self.node["location_id"] == self.location, "node and prefix locations differ")
        self.vm = asset(api, "virtual-machines", guest.name, self.vm_fields, conflict=f"lxc:{guest.vmid}")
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
                   device_id=None, mac_address=None)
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

    def deletion(self, action, target):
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
            # Registry detaches the address when it removes the VM and its net0.
            current = self.api.request("GET", "ip-addresses", self.ip["id"])
            expected = dict(self.ip, interface_id=None, updated_at=current["updated_at"])
            require(current == expected, "address changed or still attached")
            self.api.request("DELETE", "ip-addresses", self.ip["id"])
            require(self.address_record() is None, "address release not confirmed")
            self.state = "released"
        return dict(target=self.target, address=self.guest.address, state=self.state)


def allocation_policy(guest, action, target, host, address):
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
            return allocation.deletion(action, target)
    except (httpx.HTTPError, httpx.InvalidURL, KeyError, ValueError, TypeError, AttributeError):
        raise OperationError("Global Registry request or record invalid, check allocation before retrying") from None
