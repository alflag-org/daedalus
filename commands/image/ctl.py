"""Run the site's image lifecycle from the active Daedalus release."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from talos import image_cli
from scripts.infrastructure import LOCK, build


if __name__ == "__main__":
    raise SystemExit(image_cli(build, lock=LOCK))
