"""Run the site's image lifecycle from the Daedalus checkout."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from talos import image_cli
from scripts.container_images import resolve
from scripts.infrastructure import LOCK, build_images


if __name__ == "__main__":
    raise SystemExit(image_cli(build_images, lock=LOCK, resolver=resolve))
