"""Manage active checks locally on the Zabbix server, with input only on stdin."""

import hashlib
import json
import re
import sys
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("unexpected Zabbix redirect")


class Session:
    def __init__(self, settings):
        self.url = f"http://{settings['address']}/api_jsonrpc.php"
        self.http = build_opener(ProxyHandler({}), LocalOnly())
        self.headers = {"Content-Type": "application/json-rpc"}
        self.check = settings["check"]
        self.changed = False
        token = self.call("user.login", {"username": "Admin", "password": settings["password"]})
        self.headers["Authorization"] = "Bearer " + token

    def call(self, method, params):
        data = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        request = Request(self.url, data=data.encode(), headers=self.headers)
        with self.http.open(request, timeout=15) as response:
            answer = json.load(response)
        if "result" not in answer:
            raise RuntimeError(f"Zabbix rejected {method}")
        return answer["result"]

    def change(self, method, params):
        self.changed = True
        if not self.check:
            return self.call(method, params)


def registration(api, name):
    return api.call("host.get", {
        "filter": {"host": [name]}, "output": ["hostid", "host", "status", "tls_accept", "tls_connect"],
        "selectInterfaces": ["interfaceid", "ip", "type", "main", "dns", "useip"],
        "selectTags": ["tag", "value"],
    })


def require_build(host, slot):
    for tag, expected in (("managed-by", "provisioning"), ("daedalus-slot", slot)):
        if [t["value"] for t in host["tags"] if t["tag"] == tag] != [expected]:
            raise ValueError("monitoring registration belongs to another build")


def retire(api, name, slot, ip):
    hosts = registration(api, name)
    if not hosts:
        return
    host, = hosts
    require_build(host, slot)
    interface, = host["interfaces"]
    if interface["type"] != "1" or interface["main"] != "1":
        raise ValueError("unexpected registration interface")
    # Keep the host ID and history. A disabled interface must not reserve the
    # released address or target a future tenant of the same IP.
    retired = {"useip": "0", "ip": "", "dns": f"{name}.retired.invalid"}
    if host["status"] == "1" and all(interface[key] == value for key, value in retired.items()):
        return
    if interface["ip"] != ip or interface["useip"] != "1" or host["status"] not in {"0", "1"}:
        raise ValueError("monitoring registration changed before retirement")
    # Zabbix 8 replaces the entire interface list on host.update. The single
    # interface checked above must keep its ID.
    api.change("host.update", {
        "hostid": host["hostid"], "status": 1,
        "interfaces": [dict(retired, interfaceid=interface["interfaceid"])],
    })
    if not api.check:
        current, = registration(api, name)
        require_build(current, slot)
        actual, = current["interfaces"]
        if (current["hostid"] != host["hostid"] or current["status"] != "1"
                or actual["interfaceid"] != interface["interfaceid"]
                or any(actual[key] != value for key, value in retired.items())):
            raise ValueError("monitoring retirement not confirmed")


def enrollment(api, settings, name, ip):
    hosts = registration(api, name)
    psk = settings["psk"]
    slot = settings.get("slot")
    if slot and (name not in settings["senders"] or not re.fullmatch("[0-9a-f]{64}", psk)):
        raise ValueError("unexpected build enrollment")
    if hosts:
        host, = hosts
        if (host["status"] != "0" or host["tls_accept"] != "2" or host["tls_connect"] != "2"
                or not any(i["ip"] == ip and i["type"] == "1" and i["main"] == "1" for i in host["interfaces"])):
            raise ValueError("unexpected monitored identity")
        if slot:
            require_build(host, slot)
        if psk:
            hashes = [tag["value"] for tag in host["tags"] if tag["tag"] == "psk-sha256"]
            if hashes != [hashlib.sha256(psk.encode()).hexdigest()]:
                raise ValueError("monitoring key changed before resuming enrollment")
        return host["hostid"]
    if not psk or not re.fullmatch("[0-9a-f]{64}", psk) or (not slot and name not in settings["collectors"]):
        raise ValueError("expected an enrolled host")
    if api.call("hostinterface.get", {"filter": {"ip": [ip]}, "output": ["hostid"]}):
        raise ValueError("address already monitored")
    group, = api.call("hostgroup.get", {"filter": {"name": ["Provisioning"]}, "output": ["groupid"]})
    templates = api.call("template.get", {"filter": {"name": settings["templates"]}, "output": ["templateid"]})
    if len(templates) != len(settings["templates"]):
        raise ValueError("missing monitoring template")
    tags = [{"tag": "managed-by", "value": "provisioning"}, {"tag": "network", "value": settings["network"]},
            {"tag": "psk-sha256", "value": hashlib.sha256(psk.encode()).hexdigest()}]
    if slot:
        tags.append({"tag": "daedalus-slot", "value": slot})
    result = api.change("host.create", {
        "host": name, "groups": [group], "templates": templates, "tls_accept": 2, "tls_connect": 2,
        "tls_psk_identity": f"provisioning/{name}", "tls_psk": psk,
        "interfaces": [{"type": 1, "main": 1, "useip": 1, "ip": ip, "dns": "", "port": "10050"}],
        "tags": tags,
    })
    if result:
        return result["hostids"][0]


def preprocessing(kind, params):
    return [{"type": str(kind), "params": params, "error_handler": "0", "error_handler_params": ""}]


def sender_scope(settings, collector):
    # A partial rollout never implies that missing members have been removed.
    local = {sender for sender, site in settings["senders"].items() if site == settings["locations"][collector]}
    add, retire = settings["sync"], settings["retire"]
    if not add and not retire:
        return [collector, *sorted(local.intersection(settings["hosts"]))]
    if (add and retire) or list(settings["hosts"]) != [collector] or settings["psk"]:
        raise ValueError("expected one collector and one membership change")
    if not re.fullmatch("[a-z][a-z0-9-]*", add or retire):
        raise ValueError("unexpected sender identity")
    if add and add not in local:
        raise ValueError("sender belongs to a different collector")
    if retire in settings["senders"] or retire in settings["collectors"]:
        raise ValueError("refusing to retire an active sender")
    return [add or retire]


def managed_status(existing, desired, identifier, status):
    # Preserve historical values and do not claim inherited, discovered or
    # unrelated checks that happen to have the same key or title.
    if existing["templateid"] != "0" or existing["flags"] != "0" or any(
            existing[k] != v for k, v in desired.items()):
        raise ValueError("conflicting Vector check")
    if existing["status"] != status:
        return {identifier: existing[identifier], "status": status}


def checks(api, settings, name, hostid):
    collector = name in settings["collectors"]
    master = "web.page.get[http://127.0.0.1:9598/metrics]"
    items, triggers, parents, statuses = {}, {}, {}, {}
    retiring = bool(settings["retire"])
    scoped = retiring or bool(settings["sync"])
    archive = name in settings["archive"]

    def item(key, title, kind="3", units="", *, path=None, condition=None, parent=master, enabled=None):
        items[key] = {"key_": key, "name": title, "value_type": kind, "type": "7", "delay": "60s", "units": units}
        if enabled is not None:
            statuses[title] = "0" if enabled else "1"
        if path:
            parents[key] = parent
            items[key].update(type="18", delay="0", preprocessing=preprocessing(12, path))
        if condition:
            triggers[title] = condition.replace("@", f"/{name}/{key}")

    units = ["vector.service"]
    if collector:
        units.append("vector-ingress.service")
    if name in settings["proxmox_readers"]:
        units.append("vector-proxmox.service")
    for unit in dict.fromkeys([*units, *settings.get("units", [])]):
        if not re.fullmatch(r"[a-zA-Z0-9@_.-]+\.service", unit):
            raise ValueError("invalid monitored unit")
        # Use the same names and keys as the standard service-units play.
        key = f"systemd.unit.info[{unit},ActiveState]"
        item(key, f"Service {unit} active state", "1")
        items[key]["delay"] = "30s"
        triggers[f"Service {unit} is inactive"] = f'count(/{name}/{key},2m,"ne","active")>=4'
    item(master, "Vector metrics", "4", condition="nodata(@,5m)=1")
    items[master]["preprocessing"] = preprocessing(21, settings["metrics"])
    item("vector.buffer", "Vector disk buffer utilization", "0", "%", path="$.buffer", condition="min(@,5m)>80")
    for key in ("errors", "discarded", "received"):
        item("vector." + key, "Vector " + key + " total", path="$." + key,
             condition="change(@)>0" if key != "received" else None)
    item("vfs.file.contents[/etc/vector/certificate-expiry]", "Vector certificate expiry", units="unixtime",
         condition="last(@)<now()+2592000")
    if collector:
        item("vfs.fs.size[/var/log/central,pfree]", "Vector log space remaining", "0", "%", condition="last(@)<20")
        space = f"/{name}/vfs.fs.size[/var/log/central,pfree]"
        triggers["Vector log volume may fill within a day"] = (
            f"count({space},6h)>=60 and timeleft({space},6h,0)>=0 and timeleft({space},6h,0)<86400"
        )
        item("vector.persisted", "Vector log modification times", "4", condition="nodata(@,5m)=1")
        for sender in sender_scope(settings, name):
            item(f"vector.last_seen[{sender}]", "Vector last log from " + sender, units="unixtime",
                 path=f"$.seen['{sender}']", condition="nodata(@,5m)=1 or last(@)<now()-300", enabled=not retiring)
            item(f"vector.last_persisted[{sender}]", "Vector last write from " + sender, units="unixtime",
                 path=f"$['{sender}']", parent="vector.persisted", condition="nodata(@,5m)=1 or last(@)<now()-300",
                 enabled=not retiring)
            item(f"vfs.file.contents[/var/lib/vector-archive/{sender}.last]", "Vector last archive from " + sender,
                 units="unixtime", condition="nodata(@,3h)=1 or last(@)<now()-10800", enabled=archive and not retiring)
        if scoped:
            # Changing one sender must not reconfigure collector-wide checks.
            items = {k: v for k, v in items.items() if v["name"] in statuses}
            triggers = {k: v for k, v in triggers.items() if k in statuses}
        else:
            item("vfs.file.time[/var/lib/vector-archive/success,modify]", "Vector archive last success",
                 units="unixtime", condition="nodata(@,2h)=1 or last(@)<now()-7200", enabled=archive)
            item("vfs.file.contents[/var/lib/vector-archive/oldest]", "Vector oldest pending archive",
                 units="unixtime", condition="last(@)>0 and last(@)<now()-10800", enabled=archive)

    keys = set(items).union(parents[k] for k in items if k in parents)
    current = api.call("item.get", {"hostids": [hostid], "filter": {"key_": sorted(keys)},
                       "output": ["itemid", "key_", "name", "delay", "type", "value_type", "units",
                                  "master_itemid", "status", "templateid", "flags"],
                       "selectPreprocessing": ["type", "params", "error_handler", "error_handler_params"]})
    existing = {row["key_"]: row for row in current}
    status_changes = []
    for dependent in (False, True):
        create, update = [], []
        for key, desired in items.items():
            if (desired["type"] == "18") != dependent:
                continue
            old = existing.get(key)
            status = statuses.get(desired["name"])
            if status == "1" and not old:
                continue
            if dependent:
                if parents[key] not in existing:
                    raise ValueError("apply Vector checks on the collector before changing its sender list")
                desired["master_itemid"] = existing[parents[key]]["itemid"]
            if not old:
                create.append(dict(desired, hostid=hostid))
            elif old["name"] != desired["name"]:
                raise ValueError("item key belongs to a different check")
            elif status is not None:
                change = managed_status(old, desired, "itemid", status)
                if change:
                    status_changes.append(change)
            elif any(old[k] != v for k, v in desired.items()):
                update.append(dict(desired, itemid=old["itemid"]))
        if create:
            result = api.change("item.create", create)
            if api.check:
                return
            for definition, identifier in zip(create, result["itemids"], strict=True):
                existing[definition["key_"]] = {"itemid": identifier}
        if update:
            api.change("item.update", update)
    current = api.call("trigger.get", {"hostids": [hostid], "filter": {"description": list(triggers)},
                       "output": ["description", "triggerid", "expression", "status", "templateid", "flags"],
                       "expandExpression": True})
    by_name = {row["description"]: row for row in current}
    if len(by_name) != len(current):
        raise ValueError("ambiguous trigger description")
    create, update = [], []
    for title, expression in triggers.items():
        old = by_name.get(title)
        status = statuses.get(title)
        if not old:
            if status != "1":
                create.append({"description": title, "expression": expression, "priority": 4})
        elif old["expression"] != expression:
            raise ValueError("conflicting trigger expression")
        elif status is not None:
            change = managed_status(old, {"expression": expression}, "triggerid", status)
            if change:
                update.append(change)
    if status_changes:
        api.change("item.update", status_changes)
    if create:
        api.change("trigger.create", create)
    if update:
        api.change("trigger.update", update)


def main(settings):
    api = Session(settings)
    try:
        if "retired_host" in settings:
            retire(api, settings["retired_host"], settings["slot"], settings["retired_address"])
        else:
            if settings["psk"] and len(settings["hosts"]) != 1:
                raise ValueError("enroll exactly one host")
            if settings["sync"] or settings["retire"]:
                if len(settings["hosts"]) != 1 or next(iter(settings["hosts"])) not in settings["collectors"]:
                    raise ValueError("expected one collector")
            for name, ip in settings["hosts"].items():
                identifier = enrollment(api, settings, name, ip)
                if identifier:
                    checks(api, settings, name, identifier)
    finally:
        api.call("user.logout", [])
    print("changed" if api.changed else "unchanged")


if __name__ == "__main__":
    main(json.load(sys.stdin))
