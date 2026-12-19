"""Configure one inventory host without changing its lifecycle or service membership."""

import argparse
import fcntl
import getpass
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import warnings
from contextlib import contextmanager, nullcontext
from ipaddress import IPv4Address
from pathlib import Path
from uuid import UUID

import yaml

from atlas_core import get_paths
from atlas_core.execution import get_run_directory, temporary_run_directory
from atlas_core.secrets import (
    SecretConfigurationError,
    SecretResolutionError,
    load_provider,
)


ROOT = Path(__file__).resolve().parents[1]
TALOS_CONFIG = Path("/etc/talos/config.yml")
REQUIREMENTS = ROOT / "inventories/default/secret-requirements"
COMPONENTS = {
    "foundation": ("foundation", "none"),
    "applications": ("services/applications", "none"),
    "dns-recursive": ("services/dns", "none"),
    "dns-authoritative": ("services/dns", "none"),
    "monitoring": ("services/zabbix-agent", "zabbix-agent"),
}
UBUNTU_COMPONENTS = {
    "nginx": ("nginx", "none"),
    "gameap-panel": ("services/gameap", "gameap-panel"),
    "gameap-daemon": ("services/gameap", "none"),
    "yomiage": ("services/yomiage", "yomiage"),
    "github-runner": ("services/github-runner", "none"),
    "zabbix-server": ("services/zabbix-server", "zabbix-server"),
}


def check_host(host):
    if (not host or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", host)
            or host in {"all", "default", "localhost", "ungrouped"}):
        raise ValueError("expected a single inventory hostname")


def component_inputs(component, host, address, machine_id, *, ubuntu=False):
    """Bind a selected component to one inventory address and, on Fedora, its UUID."""
    check_host(host)
    available = COMPONENTS | UBUNTU_COMPONENTS if ubuntu else COMPONENTS
    if component not in available or not address:
        raise ValueError("invalid component target")
    play, file = available[component]
    values = {
        "recipe_host": host,
        "recipe_address": str(IPv4Address(address)),
        "recipe_component": component,
        "recipe_playbook": f"../components/{play}.yml",
    }
    if not ubuntu:
        if not machine_id or not UUID(machine_id).int:
            raise ValueError("missing hardware identity")
        values["recipe_machine_id"] = str(UUID(machine_id))
    required = declarations(REQUIREMENTS / f"{file}.yml")
    if required.keys() & values.keys():
        raise SecretConfigurationError("conflicting component secrets")
    guard = "ubuntu.yml" if ubuntu else "recipe.yml"
    return ROOT / "playbooks/operations" / guard, required, values


def bin_dir():
    if os.environ.get("ATLAS_ENVIRONMENT"):
        return Path(os.environ["ATLAS_ENVIRONMENT"]) / "bin"
    return Path(sys.executable).parent


def environment():
    env = {key: value for key, value in os.environ.items() if not key.startswith("ANSIBLE_")}
    env.update({
        "ANSIBLE_CONFIG": str(ROOT / "ansible.cfg"),
        "ANSIBLE_LOG_PATH": os.devnull,
        "ANSIBLE_DEBUG": "False",
        "ANSIBLE_CACHE_PLUGIN": "memory",
        "ANSIBLE_RETRY_FILES_ENABLED": "False",
        "ANSIBLE_STDOUT_CALLBACK": "ansible.builtin.default",
        "ANSIBLE_LOAD_CALLBACK_PLUGINS": "False",
    })
    return env


class SecretText(str):
    """Ansible values must remain literal, even when they contain Jinja syntax."""


class SecretDumper(yaml.SafeDumper):
    """Encode only string values with Ansible's supported unsafe scalar tag."""


SecretDumper.add_representer(
    SecretText, lambda dumper, value: dumper.represent_scalar("!unsafe", str(value))
)


class DeclarationLoader(yaml.SafeLoader):
    """Reject duplicate variable declarations."""


def construct_mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise SecretConfigurationError("duplicate required secret variable")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


DeclarationLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping)


def declarations(path):
    try:
        with path.open(encoding="utf-8") as handle:
            # This SafeLoader subclass only rejects duplicate keys.
            raw = yaml.load(handle, Loader=DeclarationLoader)  # noqa: S506
        if not isinstance(raw, dict) or set(raw) != {"required_secrets"}:
            raise ValueError
        mapping = raw["required_secrets"]
        if not isinstance(mapping, dict):
            raise TypeError
        for variable, name in mapping.items():
            if (
                not isinstance(variable, str)
                or not re.fullmatch(r"[a-z][a-z0-9_]*", variable)
                or variable.startswith(("ansible_", "atlas_"))
                or not isinstance(name, str)
            ):
                raise ValueError
        return mapping
    except Exception:
        raise SecretConfigurationError("invalid required secret declaration") from None


def _stop(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    # A terminated group leader does not prove its descendants have exited.
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def resolve(names):
    names = list(dict.fromkeys(names))
    resolved = load_provider().get_many(names) if names else {}
    if not isinstance(resolved, dict) or any(
        not isinstance(resolved.get(name), str) or not resolved[name] for name in names
    ):
        raise SecretResolutionError("required secrets could not be resolved")
    return resolved


def run(playbook, required, arguments, *, resolved=None, transient=None):
    """Resolve all values, use owner-only volatile storage, and remove it on exit."""
    transient = {} if transient is None else transient
    if any(not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", key)
           or key.startswith(("ansible_", "atlas_")) or key in required
           or not isinstance(value, str) or not value
           for key, value in transient.items()):
        raise SecretConfigurationError("invalid transient secret input")
    if resolved is None:
        resolved = resolve(required.values())
    values = {variable: SecretText(resolved[name]) for variable, name in required.items()}
    values.update({variable: SecretText(value) for variable, value in transient.items()})
    try:
        managed = get_run_directory()
    except (ValueError, OSError):
        raise SecretConfigurationError("volatile secret storage is unavailable") from None
    # The supervisor owns managed storage until the entire execution group stops.
    storage = (nullcontext(Path(tempfile.mkdtemp(prefix="provision-", dir=managed)))
               if managed is not None else temporary_run_directory())
    previous = {number: signal.getsignal(number) for number in (signal.SIGTERM, signal.SIGINT)}

    spawning = False
    pending_signal = None

    def interrupted(signum, frame):
        nonlocal pending_signal
        if spawning:
            pending_signal = signum
            return
        raise SystemExit(128 + signum)

    for number in previous:
        signal.signal(number, interrupted)
    try:
        with storage as directory:
            path = Path(directory) / "vars.yml"
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                yaml.dump(values, handle, Dumper=SecretDumper)
            del values, resolved
            env = environment()
            env["ANSIBLE_LOCAL_TEMP"] = str(Path(directory) / "ansible")
            if "recipe_host" in transient:
                env["ANSIBLE_HOST_PATTERN_MISMATCH"] = "error"
                env["ANSIBLE_HOST_KEY_CHECKING"] = "True"
            binaries = bin_dir()
            argv = [
                str(binaries / "python"), str(ROOT / "scripts/ansible_runner.py"),
                str(binaries / "ansible-playbook"), str(playbook), *arguments, "--extra-vars", f"@{path}",
            ]
            # Ansible can render secrets in parser errors as well as task output.
            process = None
            try:
                spawning = True
                try:
                    process = subprocess.Popen(argv, cwd=ROOT, env=env, start_new_session=managed is None,
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                finally:
                    spawning = False
                if pending_signal is not None:
                    raise SystemExit(128 + pending_signal)
                result = process.wait()
            except BaseException:
                for number in previous:
                    signal.signal(number, signal.SIG_IGN)
                if process is not None:
                    if managed is None:
                        _stop(process)
                    else:
                        process.kill()
                        process.wait()
                raise
            if managed is None:
                _stop(process)
            result = 128 - result if result < 0 else result
            print(f"provision: Ansible exited with status {result}")
            return result
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)


def read_target(host):
    # Isolate Ansible initialization and its diagnostics from the secret consumer.
    result = subprocess.run(
        [bin_dir() / "python", "-m", "scripts.target", host], cwd=ROOT, env=environment(),
        check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    return json.loads(result.stdout)


def guest_uuid(host):
    # Talos owns the provider implementation and its dedicated dependencies.
    python = get_paths().environment("python", "talos") / "bin/python"
    result = subprocess.run(
        [python, "-I", ROOT / "scripts/talos_identity.py", host], cwd=ROOT, env=environment(),
        check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    return str(UUID(result.stdout.decode().strip()))


@contextmanager
def recipe_lock(delegated):
    # host-ctl holds the same lock while it delegates a single component.
    if delegated or not TALOS_CONFIG.exists():
        yield
        return
    with TALOS_CONFIG.open("rb") as config:
        fcntl.flock(config, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def configure(host, args):
    check_host(host)
    with recipe_lock(args.component):
        target = read_target(host)
        ubuntu = target["platform"] == "ubuntu"
        components = ["foundation", *target["components"]]
        if len(set(components)) != len(components):
            raise ValueError("duplicate components")
        address = target["address"]
        identity = target.get("machine_id")
        if args.component:
            if (ubuntu or args.component not in components or args.address != address
                    or (identity and str(UUID(args.machine_id)) != identity)):
                raise ValueError("component does not match the allocation")
            components = [args.component]
            identity = args.machine_id
        elif target["platform"] == "vm":
            identity = guest_uuid(host)

        steps = [component_inputs(component, host, address, identity, ubuntu=ubuntu)
                 for component in components]
        # A missing late credential must not leave foundation partially applied.
        resolved = resolve(name for _, required, _ in steps for name in required.values())
        mode = "dry-run" if args.dry_run else "apply"
        arguments = ["--limit", host] + (["--check"] if args.dry_run else [])
        for playbook, required, values in steps:
            print(f"provision: {mode} {host} {values['recipe_component']}", flush=True)
            status = run(playbook, required, arguments, transient=values, resolved=resolved)
            if status:
                return status
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="provision", description=__doc__, allow_abbrev=False,
        usage=("%(prog)s HOST [--dry-run]\n"
               "       %(prog)s PLAYBOOK --limit TARGET --required-secrets FILE [--prompt-secret VARIABLE] [--dry-run]\n"
               "       %(prog)s --component NAME --limit HOST --address IPV4 --machine-id UUID"),
    )
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("target", metavar="HOST|PLAYBOOK", nargs="?")
    selection.add_argument("--component", choices=COMPONENTS, help="single component delegated by Talos")
    parser.add_argument("--address", help="inventory address supplied by Talos")
    parser.add_argument("--machine-id", help="hardware UUID supplied by Talos")
    parser.add_argument("--required-secrets", type=Path)
    parser.add_argument("--limit")
    parser.add_argument("--dry-run", action="store_true", help="run the selected tasks in Ansible check mode")
    parser.add_argument("--prompt-secret", action="append", default=[], metavar="VARIABLE",
                        help="read a one-shot secret without terminal echo; never requested in a dry run")
    args = parser.parse_args(argv)
    try:
        if args.component:
            if not (args.limit and args.address and args.machine_id) or args.required_secrets or args.prompt_secret:
                parser.error("components require --limit, --address and --machine-id and own their secrets")
            return configure(args.limit, args)
        if args.address is not None or args.machine_id is not None:
            parser.error("only --component accepts --address and --machine-id")
        if args.limit is None and args.required_secrets is None and not args.prompt_secret:
            return configure(args.target, args)
        if not args.limit or not args.required_secrets or Path(args.target).suffix not in {".yml", ".yaml"}:
            parser.error("operations require a YAML playbook, --limit and --required-secrets")
        arguments = ["--limit", args.limit] + (["--check"] if args.dry_run else [])
        transient = {}
        required = declarations(args.required_secrets)
        if (len(set(args.prompt_secret)) != len(args.prompt_secret)
                or any(not re.fullmatch(r"[a-z][a-z0-9_]*", key)
                       or key.startswith(("ansible_", "atlas_")) or key in required
                       for key in args.prompt_secret)):
            raise SecretConfigurationError("invalid transient secret declaration")
        if not args.dry_run:
            # Fail closed if getpass cannot disable echo; never fall back to stdin echo.
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                for key in args.prompt_secret:
                    transient[key] = getpass.getpass(f"{key}: ")
        return run(Path(args.target), required, arguments, transient=transient)
    except BlockingIOError:
        print("provision: another recipe is active", file=sys.stderr)
        return 2
    except (SecretConfigurationError, SecretResolutionError):
        print("provision: check the required secret declarations and Atlas provider", file=sys.stderr)
        return 2
    except (OSError, EOFError, getpass.GetPassWarning):
        print("provision: check the controller environment and input", file=sys.stderr)
        return 2
    except (subprocess.CalledProcessError, ValueError):
        print("provision: verify the inventory, deployed Talos configuration and running machine identity", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
