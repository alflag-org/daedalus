"""Read one node's structured journal on the Atlas controller."""

import json
from pathlib import Path
import re
import sys
import time

from atlas_core.secrets import load_provider
from talos.cli import authorization, token_names
from talos.http import client
from talos.proxmox import Proxmox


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
    if not end or page[1] != {"ty": "host", "h": node}:
        raise ValueError("unexpected node")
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
        print(f"<{priority}>" + json.dumps(record, ensure_ascii=False), file=output)
    output.flush()
    return end


def collect(alias, url, server_name, node):
    names = token_names(alias)
    headers = authorization(load_provider().get_many(names), names)
    state = Path("cursor")
    cursor = state.read_text() if state.exists() else None
    with client(url, headers) as session:
        api = Proxmox(session, server_name)
        while True:
            params = {"startcursor": cursor} if cursor else {"lastentries": 100}
            page = api.get(f"/nodes/{node}/journal", structured=1, **params)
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
