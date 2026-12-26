"""Confirm a collector receipt without exporting log records from the receiver."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import re
import sys


def delivered(root, host, probe, started, now):
    if not re.fullmatch("[a-z][a-z0-9-]{0,62}", host):
        raise ValueError("invalid sender name")
    if probe == "heartbeat":
        match = ("heartbeat", "vector", "Vector heartbeat")
    elif re.fullmatch("[0-9a-f]{32}", probe):
        match = ("journald", "daedalus-acceptance", probe)
    else:
        raise ValueError("invalid delivery marker")
    # Check both receipt hours through UTC midnight. Limit work on busy collectors.
    for hour in (now, now - timedelta(hours=1)):
        path = root / hour.strftime("%Y/%m/%d") / host / hour.strftime("%H.jsonl")
        if path.resolve() != path or not path.is_file():
            continue
        with path.open("rb") as log:
            log.seek(max(0, log.seek(0, 2) - 16 * 1024 * 1024))
            if log.tell():
                log.readline()
            for line in log:
                if match[2].encode() not in line or not line.endswith(b"\n"):
                    continue
                try:
                    row = json.loads(line)
                    received = datetime.fromisoformat(row["received_at"])
                    if (received.tzinfo is not None and started <= received <= now and row["host"] == host
                            and (row["source"], row["service"], row["message"]) == match):
                        return True
                except (ValueError, KeyError, TypeError):
                    continue
    return False


if __name__ == "__main__":
    sender, token, clock = sys.argv[1:]
    threshold = datetime.fromtimestamp(int(clock), UTC)
    if token == "heartbeat":
        threshold -= timedelta(minutes=2)
    sys.exit(0 if delivered(Path("/var/log/central"), sender, token, threshold, datetime.now(UTC)) else 1)
