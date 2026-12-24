"""Report modification times of nonempty Vector logs without reading their contents."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import stat


def persisted(root, now):
    # Include the last hour across midnight while the next heartbeat is in flight.
    result = {}
    for hour in (now - timedelta(hours=1), now):
        day = root / hour.strftime("%Y/%m/%d")
        for path in day.glob(f"*/{hour:%H}.jsonl"):
            if path.resolve() != path:
                continue
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISREG(info.st_mode) and info.st_size:
                sender = path.parent.name
                result[sender] = max(result.get(sender, 0), int(info.st_mtime))
    return result


if __name__ == "__main__":
    print(json.dumps(persisted(Path("/var/log/central"), datetime.now(UTC))))
