"""Run the site's host lifecycle from the active Daedalus release."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from talos import host_cli
from scripts.infrastructure import LOCK, build_host_operations


if __name__ == "__main__":
    raise SystemExit(host_cli(build_host_operations, lock=LOCK))
