"""Validate recipe names without allocating a hostname outside Registry."""

from datetime import UTC, datetime
import re

DEFAULT_TEMPLATE = "{family}{serial:02d}"
HOSTNAME = re.compile(r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")
_WIDTH = r"(?:[1-9]|[1-5][0-9]|6[0-3])"
_PART = re.compile(
    r"[a-z0-9-]+|\{(?:family|location|provider|zone|platform|timestamp|"
    rf"serial(?::0{_WIDTH}d)?|random:{_WIDTH})\}}"
)


def check_template(template, scope="global"):
    if scope not in ("global", "location", "provider"):
        raise ValueError("unknown serial scope")
    if (not isinstance(template, str) or not 1 <= len(template) <= 512
            or "".join(_PART.findall(template)) != template):
        raise ValueError("invalid hostname template")


def fixed(template):
    return not any(token in template for token in ("{serial", "{timestamp}", "{random:"))


def expand(template, *, family, location, scope, zone, kind, serial=None, created_at=None, assigned=None):
    """Preview a recipe or check the exact name issued by Registry."""
    check_template(template)
    values = dict(family=family, location=location, provider=scope, zone=zone,
                  platform={"qemu": "vm", "lxc": "lxc"}[kind])
    name = ""
    for part in _PART.findall(template):
        key = part[1:-1] if part.startswith("{") else None
        if key is None:
            value = part
        elif key.startswith("random:"):
            count = int(key[7:])
            value = "x" * count if assigned is None else assigned[len(name):len(name) + count]
            if len(value) != count or not re.fullmatch("[a-z0-9]+", value):
                raise ValueError("invalid random hostname component")
        elif key.startswith("serial"):
            if type(serial) is not int or serial < 1:
                raise ValueError("missing positive serial")
            width = int(key.removeprefix("serial:0").removesuffix("d")) if ":" in key else 1
            value = str(serial).zfill(width)
        elif key == "timestamp":
            value = (datetime.fromisoformat(created_at).astimezone(UTC).strftime("%Y%m%d%H%M%S")
                     if created_at else "0" * 14)
        else:
            value = values[key]
        name += value
    if not HOSTNAME.fullmatch(name):
        raise ValueError("template must produce one lowercase hostname up to 63 characters")
    if assigned is not None and (name != assigned or ("{serial" in template) != (serial is not None)):
        raise ValueError("reserved hostname differs from the request")
    return name
