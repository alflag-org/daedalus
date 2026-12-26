"""Family allocation and conditional progress updates for one host operation."""

from dataclasses import asdict, replace
from datetime import UTC, datetime
from hashlib import sha256
from ipaddress import IPv4Address
from pathlib import Path
import json
import os
import re
from secrets import token_bytes
from uuid import uuid4

from atlas_core import get_paths
from atlas_core.secrets import load_provider
import talos

from inventories.default import naming
from inventories.default.builds import FAMILIES, POOLS
from inventories.default.machines import GROUP_NAMES, Guest
from inventories.default.network import network
from inventories.default.placements import Placement, STAGING
from inventories.default.providers import PROVIDERS
from inventories.default.recipes import RECIPES, build_recipe, legacy_family
from scripts import acceptance
from scripts.global_registry import CURRENT_BUILD, ReservationConflict, identifier, one, read_inventory, require, slot_for
from scripts.infrastructure import build, host_operations, OPERATOR_KEY
from scripts.operation_log import record


def spec(server, recipe):
    """Pin the machine and service choices independently of generated device IDs."""
    vm = isinstance(server, Guest)
    disks = []
    for disk in server.disks if vm else server.mounts:
        definition = asdict(disk)
        for name in ("uuid", "volume_id"):
            definition.pop(name, None)
        if vm:
            definition["serial"] = definition.pop("serial_template") or disk.serial
        disks.append(definition)
    boot = (server.boot_disk or server.provider.boot_disks.get(server.storage)) if vm else None
    settings = dict(components=recipe.components, groups=recipe.extra_groups, disks=disks,
                    boot=asdict(boot) if boot else None, storage=server.storage,
                    cpu=getattr(server, "cpu_model", None), bridge=server.provider.bridge,
                    network=server.provider.zones[server.zone], image_sha256=server.template.sha256,
                    preparation=getattr(server.template, "recipe_sha256", None))
    return dict(image=server.template.name, zone=server.zone, cores=server.cores, memory_mib=server.memory_mib,
                disk_gib=server.disk_gib, digest=sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest())


def choose(used, rows, provider, key, floor, serial_scope="global"):
    vmids = used["ids"] | {i.vmid for i in provider.templates}
    names, macs = used["names"].copy(), used["macs"].copy()
    for item in rows:
        # Registry owns serials. A custom hostname can resemble another family's legacy name.
        names.discard(item["name"])
        if item["family"] == key and item["serial"] is not None and (
                serial_scope == "global" or (serial_scope == "location" and item["location"] == provider.location)
                or (serial_scope == "provider" and item["scope"] == provider.cluster)):
            floor = max(floor, item["serial"])
        macs.add(item["mac"])
        if item["scope"] == provider.cluster:
            vmids.add(item["vmid"])
    for item in STAGING:
        if item.provider.cluster == provider.cluster:
            vmids.add(item.vmid)
    number = max([floor] + [int(name[len(key):]) for name in names if legacy_family(name) == key])
    vmid = next(i for i in range(100, 1_000_000_000) if i not in vmids)
    while True:
        mac = (b"\x02" + token_bytes(5)).hex(":")
        if mac not in macs:
            return number, vmid, mac


def sample(key, policy, recipe):
    provider = PROVIDERS["proxmox", policy.scope]
    try:
        return naming.expand(recipe.name_template, family=key, location=provider.location,
                             scope=policy.scope, zone=policy.zone, kind=policy.kind,
                             serial=(policy.minimum_serial or 0) + 1)
    except ValueError as error:
        raise talos.ConfigurationError(str(error)) from None


def proposal(api, key, policy, recipe, preview):
    numbered = "{serial" in recipe.name_template
    if (numbered and policy.minimum_serial is None) or (policy.scope, policy.zone) not in POOLS:
        raise talos.ConfigurationError("review the automatic address pool and any serial floor in builds.py")
    snapshot = read_inventory()
    provider = snapshot.providers["proxmox", policy.scope]
    acceptance.preflight(recipe, snapshot, location=provider.location)
    start, end = POOLS[policy.scope, policy.zone]
    prefix = network(provider.zones, policy.zone, start)
    require(prefix == network(provider.zones, policy.zone, end) and IPv4Address(start) <= IPv4Address(end),
            "invalid automatic address range")
    prefix_row = one(row for row in api.rows("prefixes", q=str(prefix)) if row["cidr"] == str(prefix))
    require(prefix_row, "missing prefix")
    talos.public_key(OPERATOR_KEY.read_text().strip())
    # The preview resolves requirements only. Registry exclusively owns final numbering.
    placement = Placement(preview, start, 100, policy.kind, "02:00:00:00:00:01",
                          scope=policy.scope, zone=policy.zone, build={"disks": []})
    server = recipe.machine(placement, provider)
    recipe.check_placement(server)
    require(len(server.disks if isinstance(server, Guest) else server.mounts) <= 63, "too many data volumes")
    image = server.template
    with talos.provider_api(provider, load_provider().get_many) as pve:
        talos.ensure_image(provider, pve, image)
        used = talos.occupied(provider, pve, image.node)
    for row in api.rows("virtual-machines", source="proxmox", source_scope=policy.scope):
        if re.fullmatch(r"(qemu|lxc):[1-9][0-9]*", row["source_id"] or ""):
            used["ids"].add(int(row["source_id"].split(":")[1]))
    for row in api.rows("interfaces"):
        used["macs"].add((row["mac_address"] or "").lower())
    for r in snapshot.placements:
        if r.scope == provider.cluster and r.vmid:
            used["ids"].add(r.vmid)
    registered = set()
    for ip in api.rows("ip-addresses"):
        registered.add(ip["address"])
        marker = re.fullmatch(r"daedalus (?:reserved|bound|deleting) ([^/]+)/[^/]+/([0-9]+)(?:/([^/]+))?",
                              ip["description"] or "")
        if marker:
            if marker[1] == policy.scope:
                used["ids"].add(int(marker[2]))
            if marker[3] and marker[3].startswith("lxc:"):
                used["macs"].add(marker[3][4:].lower())
    blocked = (used["addresses"] | {item.address for item in STAGING}) - registered
    require(not any(IPv4Address(start) <= IPv4Address(ip) <= IPv4Address(end) for ip in blocked),
            "register conflicting fixed addresses before using the pool")
    floor, vmid, mac = choose(used, api.rows("builds"), provider, key, policy.minimum_serial or 0, recipe.serial_scope)
    # Never inherit host-specific settings from a retired or independently managed guest.
    host_vars = Path(__file__).resolve().parents[1] / "inventories/default/host_vars"
    excluded = GROUP_NAMES | used["names"] | {p.name for p in STAGING} | {p.stem for p in host_vars.iterdir()}
    return dict(request_id=str(uuid4()), lease_id=str(uuid4()), family=key, scope=policy.scope, node=image.node,
                name_template=recipe.name_template, serial_scope=recipe.serial_scope, location=provider.location,
                excluded_names=sorted(name for name in excluded if naming.HOSTNAME.fullmatch(name)),
                kind=policy.kind, vmid=vmid, mac=mac, minimum_serial=floor if numbered else 0, prefix_id=prefix_row["id"],
                pool_start=start, pool_end=end, spec=spec(server, recipe))


def reserve(api, key):
    # Persist the exact non-secret request before sending it. A lost response cannot allocate a second guest.
    path = get_paths().var / f"create-{key}.json"
    if path.exists():
        fields = json.loads(path.read_text())
        require(fields["family"] == key, "wrong pending request")
    else:
        policy = FAMILIES.get(key)
        if policy is None or key not in RECIPES:
            raise talos.ConfigurationError("family is not enabled for creation")
        recipe = build_recipe(RECIPES[key])
        preview = sample(key, policy, recipe)
        if naming.fixed(recipe.name_template):
            existing = one(api.rows("builds", name=preview, include_deleted=1))
            if existing:
                require(existing["name"] == preview and existing["family"] == key
                        and existing["scope"] == policy.scope and existing["kind"] == policy.kind
                        and existing["location"] == PROVIDERS["proxmox", policy.scope].location
                        and existing["spec"]["zone"] == policy.zone and existing["serial"] is None
                        and naming.fixed(existing["name_template"]), "fixed name belongs to a different allocation")
                require(existing["state"] != "DELETED", "fixed name has been retired")
                return existing, str(uuid4())
        for item in api.rows("builds", family=key):
            if item["state"] != "READY":
                raise talos.OperationError(f"{item['name']} {item['state']}: inspect with host-ctl status --host {item['name']}")
        fields = proposal(api, key, policy, recipe, preview)
        with path.open("x", encoding="utf-8") as out:
            json.dump(fields, out)
            out.flush()
            os.fsync(out.fileno())
    row = one(api.rows("builds", request_id=identifier(fields["request_id"])))
    if not row:
        try:
            row = api.request("POST", "builds", fields=fields)
        except ReservationConflict:
            row = one(api.rows("builds", request_id=fields["request_id"]))
            if not row:
                path.unlink()
                raise
    require(all(row[k] == v for k, v in fields.items() if k not in ("lease_id", "excluded_names"))
            and row["name"] not in fields.get("excluded_names", ()), "unexpected reservation")
    if "name_template" in fields:
        try:
            naming.expand(fields["name_template"], family=key, location=row["location"], scope=row["scope"],
                          zone=row["spec"]["zone"], kind=row["kind"], serial=row["serial"],
                          created_at=row["created_at"], assigned=row["name"])
        except ValueError:
            raise talos.OperationError("hostname differs from the issued reservation, inspect before retry") from None
    print(f"Allocated {row['name']} {row['address']} {row['scope']}/{row['node']}/{row['vmid']}", flush=True)
    path.unlink()
    require(row["state"] == "RESERVED" and row["lease_id"] == fields["lease_id"],
            "request already processed, inspect the named guest")
    return row, fields["lease_id"]


class Operation:
    def __init__(self, api, row, lease, action):
        self.api = api
        self.row = row
        self.name = row["name"]
        self.lease = lease
        self.action = action
        self.readonly = action != "create" or row["state"] == "READY"
        self.step = "placement"
        self.slot = f"{row['scope']}/{row['node']}/{row['vmid']}"

    def update(self, state, **evidence):
        current = self.row
        fields = dict(state=state, step=self.step, version=current["version"], lease_id=self.lease, **evidence)
        row = self.api.request("PATCH", "builds", current["id"], fields=fields)
        require(row["version"] == current["version"] + 1 and row["state"] == state
                and row["request_id"] == current["request_id"] and all(row[k] == v for k, v in evidence.items()),
                "build progress not confirmed")
        self.row = row

    def attach(self, server, recipe, cleanup):
        require(server.name == self.name and server.build_family == self.row["family"]
                and slot_for(server) == self.slot and server.mac == self.row["mac"]
                and server.address == self.row["address"], "build allocation changed")
        if not self.readonly or (self.action == "delete" and self.row["identity"]):
            require(self.row["spec"] == spec(server, recipe), "build settings changed, inspect the original recipe")
        self.server = server
        self.cleanup = cleanup
        self.routes = recipe.routes
        return replace(recipe, bootstrap=self.bootstrap, operation=self)

    def recheck(self):
        require(self.api.request("GET", "builds", self.row["id"]) == self.row, "build changed, inspect before retry")

    def vm_allocation(self, action, target, host, address):
        require(host == self.name and address == self.row["address"], "allocation differs")
        return self.allocate(action, target)

    def ct_allocation(self, action, ct):
        require(ct.name == self.name and ct.vmid == self.row["vmid"] and ct.mac == self.row["mac"]
                and ct.node == self.row["node"] and ct.address.split("/")[0] == self.row["address"],
                "container allocation changed")
        result = self.allocate(action, self.slot + "/lxc:" + ct.mac)
        return result["state"] if result else None

    def allocate(self, action, target):
        self.recheck()
        if action == "power":
            require(self.row["identity"] and self.row["identity"] == target, "unbound container")
            return
        if action in ("reserve", "resume"):
            require(action != "reserve" or not self.row["identity"], "bound guest vanished")
            return
        if action == "bind":
            require(not self.row["identity"] or self.row["identity"] == target, "machine identity changed")
            self.step = "bind"
            self.update("CONFIGURING", identity=target)
            return
        identity = self.row["identity"]
        require(identity and (action == "authorize" or target == identity), "missing ownership evidence")
        if action == "begin-delete":
            self.step = "delete"
            self.update("DELETING")
        elif action == "release":
            from scripts.bootstrap import remove_key
            require(self.row["state"] == "DELETING", "missing deletion intent")
            for callback in self.cleanup:
                callback(self.server)
            remove_key(self.row)
            self.update("DELETED")
        else:
            require(action == "authorize", "invalid allocation action")
        state = {"DELETING": "deleting", "DELETED": "released"}.get(self.row["state"], "bound")
        return dict(target=identity, state=state, address=self.row["address"])

    def check_identity(self, host):
        actual = host.external_id + "/" + ("lxc:" + host.mac if host.mac else host.machine_id)
        require(host.name == self.name and host.address == self.row["address"] and actual == self.row["identity"],
                "guest differs from bound identity")
        if self.row["disks"]:
            require(dict(host.volumes) == {d["slot"]: d["volume"] for d in self.row["disks"]},
                    "guest volumes changed")

    def bootstrap(self, host, pve):
        from scripts.bootstrap import establish_key
        from scripts.disks import evidence, prepare
        self.check_identity(host)
        if not self.row["disks"]:
            self.update("CONFIGURING", disks=evidence(self.server, host))
        self.step = "ssh"
        establish_key(self, pve)
        self.step = "storage"
        prepare(self, host)

    def configuring(self, host):
        self.check_identity(host)
        self.step = "configure"
        self.update("CONFIGURING")

    def verifying(self, host):
        self.recheck()
        self.check_identity(host)
        from scripts.disks import prepare
        prepare(self, host, readonly=True)
        if not self.readonly:
            self.step = "verify"
            self.update("VERIFYING")

    def cancel_empty(self):
        # Cancel only after a complete provider read excludes guest, volumes and in-flight tasks.
        provider = self.server.provider
        with talos.provider_api(provider, load_provider().get_many) as api:
            for _ in range(2):
                used = talos.occupied(provider, api, self.row["node"])
                require(self.row["vmid"] not in used["ids"] and self.name not in used["names"]
                        and not api.get(f"/nodes/{self.row['node']}/tasks", vmid=self.row["vmid"], source="active"),
                        "inspect incomplete guest or task before releasing reservation")
                if self.row["state"] != "DELETING":
                    self.update("DELETING")
        self.update("DELETED")

    def run(self):
        state = self.row["state"]
        action = self.action
        if not self.row["identity"] and action not in ("create", "status", "delete"):
            raise talos.OperationError("no bound guest for this operation")
        if action == "delete" and self.row["identity"]:
            root = "rootfs" if self.row["kind"] == "lxc" else "scsi0"
            if not any(d["slot"] == root for d in self.row["disks"]) or any(d["retain"] for d in self.row["disks"]):
                raise talos.OperationError("missing boot volume evidence or retained data, inspect before retirement")
        if action == "create" and self.readonly:
            action = "verify"
        if state in ("DELETED", "DELETING") and action not in ("delete", "status"):
            raise talos.OperationError("retirement in progress")
        if (action not in ("create", "status", "stop", "delete") and state != "READY"
                and not (action == "start" and state == "FAILED" and self.row["identity"])):
            raise talos.OperationError("finish guest creation before this action")
        if (self.row["lease_until"] and datetime.fromisoformat(self.row["lease_until"]) > datetime.now(UTC)
                and self.row["lease_id"] != self.lease and action not in ("verify", "status")):
            raise talos.OperationError(f"{self.name} is locked by another operation until {self.row['lease_until']}")
        token = CURRENT_BUILD.set(self.row["id"])
        try:
            snapshot = read_inventory(action=action, target=self.name)
            placement, = (p for p in snapshot.placements if p.name == self.name)
            require(placement.build == self.row, "reservation changed")
            plans = [placement] if placement.kind == "lxc" else []
            site = host_operations(build(snapshot, plans=plans, operation=self), snapshot.members)
            if action == "delete" and not self.row["identity"]:
                self.cancel_empty()
                return
            if action in ("verify", "in") and self.row["ssh_public_key"]:
                from scripts.bootstrap import pin
                pin(self.row)
            if action == "create":
                acceptance.preflight(next(r for s, r in snapshot.members if s.name == self.name), snapshot,
                                     location=self.server.provider.location, target=self.name)
                if state in ("RESERVED", "FAILED"):
                    state = "CREATING"
                self.update(state)
            if action not in ("verify", "status"):
                record("host-ctl", action, self.name)
            if action in ("start", "stop", "in", "out", "status") and self.row["identity"]:
                observed = talos.host_action(site, "status", self.name, emit=lambda _: None)
                suffix = observed.get("machine_id") or "lxc:" + observed["mac"]
                require(self.row["identity"] == self.slot + "/" + suffix
                        and observed["mac"] == self.row["mac"], "unexpected machine identity")
                if action == "status":
                    health = "UNKNOWN"
                    if observed["state"] == "running" and self.row["state"] == "READY":
                        try:
                            talos.host_action(site, "verify", self.name, emit=lambda _: None)
                            health = "HEALTHY"
                        except (talos.OperationError, talos.ConfigurationError, talos.AuthenticationError):
                            health = "UNCONFIRMED"
                    observed["power"] = observed.pop("state")
                    traffic = "UNKNOWN" if self.routes else "NOT_APPLICABLE"
                    return dict(observed, health=health, traffic=traffic, observed_at=datetime.now(UTC).isoformat())
            host = talos.host_action(site, action, self.name)
            if action == "create":
                self.check_identity(host)
                self.step = "complete"
                self.update("READY")
                print(f"{self.name} READY", flush=True)
        except Exception:
            if action == "create" and self.row["lease_id"] == self.lease:
                try:
                    self.update("FAILED")
                except Exception:
                    # A lost write response must not overwrite newer progress.
                    pass
            raise
        finally:
            CURRENT_BUILD.reset(token)
