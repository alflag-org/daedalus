"""Verify the distribution's signed rootfs before constructing the site archive."""

import base64
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

import httpx
from talos import ConfigurationError, OperationError, image_name

from scripts import fedora_lxc

SIGNER = "E7FB0CAEC8173D669066514CBAEFF88C22F6E216"


def recipe_digest():
    return sha256(Path(fedora_lxc.__file__).read_bytes()).hexdigest()


def directory(release):
    return f"https://images.linuxcontainers.org/images/fedora/{release}/amd64/default/"


def require_https(request):
    if request.url.scheme != "https":
        raise OperationError("insecure rootfs redirect")


def downloads():
    return httpx.Client(follow_redirects=True, trust_env=False, timeout=90,
                        event_hooks={"request": [require_https]})


def signed_digest(client, url, folder):
    key = Path(__file__).with_name("linuxcontainers.asc").read_text().splitlines()
    keyring = folder / "images.gpg"
    keyring.write_bytes(base64.b64decode("".join(line for line in key if not line.startswith(("-", "="))),
                                        validate=True))
    sums = folder / "SHA256SUMS"
    signature = folder / "SHA256SUMS.asc"
    for path in sums, signature:
        path.write_bytes(client.get(url + path.name).raise_for_status().content)
    verifier = shutil.which("gpgv") or shutil.which("gpgv2")
    if not verifier:
        raise OperationError("install gpgv to verify Linux Containers releases")
    result = subprocess.run([verifier, "--homedir", folder, "--keyring", keyring, "--status-fd", "1",
                             signature, sums], capture_output=True, timeout=30)
    valid = f"[GNUPG:] VALIDSIG {SIGNER} ".encode()
    if result.returncode or not any(line.startswith(valid) for line in result.stdout.splitlines()):
        raise OperationError("invalid Linux Containers release signature")
    digests = re.findall(r"^([0-9a-f]{64})  rootfs\.tar\.xz$", sums.read_text(), re.MULTILINE)
    if len(digests) != 1:
        raise OperationError("missing or ambiguous rootfs checksum")
    return digests[0]


def resolve(family):
    match = re.fullmatch(r"fedora-([1-9][0-9]{1,2})-lxc-amd64", family)
    if not match:
        raise ConfigurationError("expected fedora-RELEASE-lxc-amd64")
    release = int(match[1])
    base = directory(release)
    with TemporaryDirectory() as temp, downloads() as client:
        index = client.get(base).raise_for_status().text
        builds = re.findall(r">([0-9]{8}_[0-9]{2}:[0-9]{2})/</a>", index)
        if not builds:
            raise OperationError("no Fedora container builds available")
        build = max(builds)
        digest = signed_digest(client, base + build + "/", Path(temp))
    generation = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    return dict(name=image_name(release, "lxc", generation), generation=generation,
                build=build, sha256=digest, recipe_sha256=recipe_digest())


def build(image, archive):
    if recipe_digest() != image.recipe_sha256:
        raise OperationError("container recipe changed, declare a new generation")
    url = directory(image.release) + image.build + "/"
    with TemporaryDirectory() as temp, downloads() as client:
        folder = Path(temp)
        source = folder / "rootfs.tar.xz"
        try:
            if signed_digest(client, url, folder) != image.sha256:
                raise OperationError("signed rootfs checksum differs from inventory")
            with client.stream("GET", url + source.name) as response, source.open("xb") as output:
                response.raise_for_status()
                for chunk in response.iter_bytes():
                    if output.tell() + len(chunk) > 1024 ** 3:
                        raise OperationError("unexpected rootfs size")
                    output.write(chunk)
        except httpx.HTTPError:
            raise OperationError("cannot fetch pinned rootfs, check image-ctl resolve") from None
        try:
            fedora_lxc.prepare(source, archive, image.sha256)
        except ValueError:
            raise OperationError("rootfs does not match its signed checksum") from None
