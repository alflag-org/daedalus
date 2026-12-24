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


def enrollment(api, settings, name, ip):
    hosts = api.call("host.get", {"filter": {"host": [name]}, "output": ["hostid", "host", "status",
                      "tls_accept", "tls_connect"], "selectInterfaces": ["ip", "type", "main"]})
    psk = settings["psk"]
    if hosts:
        host, = hosts
        if (host["status"] != "0" or host["tls_accept"] != "2" or host["tls_connect"] != "2"
                or not any(i["ip"] == ip and i["type"] == "1" and i["main"] == "1" for i in host["interfaces"])):
            raise ValueError("unexpected monitored identity")
        return host["hostid"]
    if not psk or not re.fullmatch("[0-9a-f]{64}", psk) or name not in settings["collectors"]:
        raise ValueError("expected an enrolled host")
    if api.call("hostinterface.get", {"filter": {"ip": [ip]}, "output": ["hostid"]}):
        raise ValueError("address already monitored")
    group, = api.call("hostgroup.get", {"filter": {"name": ["Provisioning"]}, "output": ["groupid"]})
    templates = api.call("template.get", {"filter": {"name": settings["templates"]}, "output": ["templateid"]})
    if len(templates) != len(settings["templates"]):
        raise ValueError("missing monitoring template")
    result = api.change("host.create", {
        "host": name, "groups": [group], "templates": templates, "tls_accept": 2, "tls_connect": 2,
        "tls_psk_identity": f"provisioning/{name}", "tls_psk": psk,
        "interfaces": [{"type": 1, "main": 1, "useip": 1, "ip": ip, "dns": "", "port": "10050"}],
        "tags": [{"tag": "managed-by", "value": "provisioning"}, {"tag": "network", "value": "infra"},
                 {"tag": "psk-sha256", "value": hashlib.sha256(psk.encode()).hexdigest()}],
    })
    if result:
        return result["hostids"][0]


def preprocessing(kind, params):
    return [{"type": str(kind), "params": params, "error_handler": "0", "error_handler_params": ""}]


def checks(api, settings, name, hostid):
    collector = name in settings["collectors"]
    master = "web.page.get[http://127.0.0.1:9598/metrics]"
    items, triggers = {}, {}

    def item(key, title, kind="3", units="", *, path=None, condition=None):
        items[key] = {"key_": key, "name": title, "value_type": kind, "type": "7", "delay": "60s", "units": units}
        if path:
            items[key].update(type="18", delay="0", preprocessing=preprocessing(12, path))
        if condition:
            triggers[title] = condition.replace("@", f"/{name}/{key}")

    units = ["vector.service"]
    if collector:
        units.append("vector-ingress.service")
    if name in settings["proxmox_readers"]:
        units.append("vector-proxmox.service")
    for unit in units:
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
        for sender in [name, *settings["senders"]]:
            item(f"vector.last_seen[{sender}]", "Vector last log from " + sender, units="unixtime",
                 path=f"$.seen['{sender}']", condition="nodata(@,5m)=1 or last(@)<now()-300")
        if name in settings["archive"]:
            item("vfs.file.time[/var/lib/vector-archive/success,modify]", "Vector archive last success",
                 units="unixtime", condition="nodata(@,2h)=1 or last(@)<now()-7200")
            item("vfs.file.contents[/var/lib/vector-archive/oldest]", "Vector oldest pending archive",
                 units="unixtime", condition="last(@)>0 and last(@)<now()-10800")

    current = api.call("item.get", {"hostids": [hostid], "filter": {"key_": list(items)},
                       "output": ["itemid", "key_", "name", "delay", "type", "value_type", "units", "master_itemid"],
                       "selectPreprocessing": ["type", "params", "error_handler", "error_handler_params"]})
    existing = {row["key_"]: row for row in current}
    for dependent in (False, True):
        create, update = [], []
        for key, desired in items.items():
            if (desired["type"] == "18") != dependent:
                continue
            if dependent:
                desired["master_itemid"] = existing[master]["itemid"]
            old = existing.get(key)
            if not old:
                create.append(dict(desired, hostid=hostid))
            elif old["name"] != desired["name"]:
                raise ValueError("item key belongs to a different check")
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
                       "output": ["description", "triggerid", "expression"], "expandExpression": True})
    by_name = {row["description"]: row for row in current}
    create = []
    for title, expression in triggers.items():
        if title not in by_name:
            create.append({"description": title, "expression": expression, "priority": 4})
        elif by_name[title]["expression"] != expression:
            raise ValueError("conflicting trigger expression")
    if create:
        api.change("trigger.create", create)


def main(settings):
    if settings["psk"] and len(settings["hosts"]) != 1:
        raise ValueError("enroll exactly one collector")
    api = Session(settings)
    try:
        for name, ip in settings["hosts"].items():
            identifier = enrollment(api, settings, name, ip)
            if identifier:
                checks(api, settings, name, identifier)
    finally:
        api.call("user.logout", [])
    print("changed" if api.changed else "unchanged")


if __name__ == "__main__":
    main(json.load(sys.stdin))
