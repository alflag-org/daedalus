"""Read one node's structured journal on the Atlas controller."""

import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlencode, urlsplit

from atlas_core.secrets import load_provider


SENSITIVE = re.compile(
    r"(?i)PVEAPIToken=|PVEAuthCookie=|PVE(?:VNC)?:\S+:|authorization\s*:|"
    r"(?:password|passwd|private[-_]key|secret|token|ticket)\s*[:=]|-----BEGIN .*PRIVATE KEY"
)


def forward(page, node, cursor, output):
    # PVE places cursor frames around the host and journal entries. An idle
    # response has two cursors and no host. Never checkpoint a failed write.
    if len(page) < 2 or page[0].get("ty") != "cursor" or page[-1].get("ty") != "cursor":
        raise ValueError("incomplete journal page")
    end = page[-1]["c"]
    if cursor and page[0]["c"] != cursor:
        raise ValueError("journal cursor discontinuity")
    if len(page) == 2:
        return cursor
    if not isinstance(end, str) or not end or page[1] != {"ty": "host", "h": node}:
        raise ValueError("unexpected node")
    # Validate the entire page before emitting any prefix that a retry would repeat.
    lines = []
    for event in page[2:-1]:
        if "ty" in event or type(event.get("t")) is not int or not isinstance(event.get("msg"), str):
            raise ValueError("unexpected journal entry")
        message = event["msg"]
        # Keep each JSON record within journald's stream line limit.
        if SENSITIVE.search(message):
            message = "[credential-bearing message omitted]"
        record = {"t": event["t"], "msg": message[:4096], "id": event.get("id"), "pid": event.get("pid")}
        priority = event.get("p")
        if type(priority) is not int or not 0 <= priority <= 7:
            priority = 6
        lines.append(f"<{priority}>" + json.dumps(record, ensure_ascii=False) + "\n")
    output.writelines(lines)
    output.flush()
    return end


def api_header(alias):
    names = [f"{alias}.api_token_id", f"{alias}.api_token_secret"]
    values = load_provider().get_many(names)
    token, secret = (values[key] for key in names)
    if not all(v.isascii() and v.isprintable() and v.strip() == v and v for v in (token, secret)):
        raise ValueError("invalid API credentials")
    return f"Authorization: PVEAPIToken={token}={secret}\n".encode("ascii")


def fetch(endpoint, server_name, node, header, cursor):
    params = {"startcursor": cursor} if cursor else {"lastentries": 100}
    query = urlencode({"structured": 1, **params})
    # Route to the private provider while validating the public certificate
    # name. Pass the authorization header only on stdin, never through argv.
    address = f"{server_name}:{endpoint.port}"
    result = subprocess.run([
        "/usr/bin/curl", "-q", "--silent", "--fail", "--compressed", "--max-time", "30",
        "--connect-to", f"{address}:{endpoint.netloc}", "--header", "@-",
        "--write-out", "\n%{http_code}",
        f"https://{address}/api2/json/nodes/{node}/journal?{query}",
    ], input=header, capture_output=True, env={}, check=True, timeout=35)
    body, _, status = result.stdout.rpartition(b"\n")
    if status != b"200":
        raise ValueError("journal request rejected")
    return json.loads(body)["data"]


def collect(alias, url, server_name, node):
    endpoint = urlsplit(url)
    header = api_header(alias)
    state = Path("cursor")
    cursor = state.read_text() if state.exists() else None
    while True:
        page = fetch(endpoint, server_name, node, header, cursor)
        end = forward(page, node, cursor, sys.stdout)
        if end != cursor:
            temporary = state.with_suffix(".new")
            temporary.write_text(end)
            temporary.replace(state)
            cursor = end
        time.sleep(15)


if __name__ == "__main__":
    try:
        collect(*sys.argv[1:])
    except Exception as error:
        # HTTP exceptions and journal frames may contain confidential data.
        sys.exit(f"Proxmox journal read failed ({type(error).__name__})")
