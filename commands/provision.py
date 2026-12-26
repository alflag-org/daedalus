"""Apply a service recipe to its members or one host without changing traffic or VM lifecycle."""

import argparse
import getpass
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import warnings
from contextlib import nullcontext
from ipaddress import IPv4Address
from pathlib import Path
from uuid import UUID

import yaml

from talos import AuthenticationError, OperationError, exclusive, running_uuid
from atlas_core.execution import get_run_directory, temporary_run_directory
from atlas_core.secrets import (
    SecretConfigurationError,
    SecretResolutionError,
    load_provider,
)


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from inventories.default.components import COMPONENTS, batches
from inventories.default.hosts import SNAPSHOT
from inventories.default.recipe import assignment_targets
from inventories.default.recipes import RECIPES
from scripts.global_registry import read_inventory
from scripts.infrastructure import LOCK, build
from scripts.operation_log import record

REQUIREMENTS = ROOT / "inventories/default/secret-requirements"


def check_host(host):
    if (not host or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", host)
            or host in {"all", "default", "localhost", "ungrouped"}):
        raise ValueError("expected a single inventory hostname")


def component_inputs(steps, host, address, machine_id, *, ubuntu=False, mac=None):
    """Bind one playbook invocation to its inventory address and machine identity."""
    check_host(host)
    if not steps or not address or any(step not in COMPONENTS for step in steps):
        raise ValueError("invalid component target")
    spec = COMPONENTS[steps[0]]
    values = {
        "recipe_host": host,
        "recipe_address": str(IPv4Address(address)),
        "recipe_component": ",".join(steps),
        "recipe_playbook": f"../{spec.path}",
    }
    if mac is not None:
        if ubuntu or machine_id or not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
            raise ValueError("invalid container identity")
        values["recipe_lxc_mac"] = mac
    elif not ubuntu:
        if not machine_id or not UUID(machine_id).int:
            raise ValueError("missing hardware identity")
        values["recipe_machine_id"] = str(UUID(machine_id))
    required = declarations(REQUIREMENTS / f"{spec.secrets}.yml")
    if required.keys() & values.keys():
        raise SecretConfigurationError("conflicting component secrets")
    guard = "ubuntu.yml" if ubuntu else "recipe.yml"
    return ROOT / "playbooks/operations" / guard, required, values


def bin_dir():
    if os.environ.get("ATLAS_ENVIRONMENT"):
        return Path(os.environ["ATLAS_ENVIRONMENT"]) / "bin"
    return Path(sys.executable).parent


def environment(snapshot=None):
    env = {key: value for key, value in os.environ.items() if not key.startswith("ANSIBLE_") and key != SNAPSHOT}
    if snapshot is not None:
        env[SNAPSHOT] = snapshot.dump()
    env.update({
        "PATH": str(bin_dir()) + os.pathsep + env.get("PATH", os.defpath),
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


def resolve(names, provider=None):
    names = list(dict.fromkeys(names))
    if not names:
        return {}
    if provider is None:
        provider = load_provider()
    resolved = provider.get_many(names)
    if not isinstance(resolved, dict) or any(
        not isinstance(resolved.get(name), str) or not resolved[name] for name in names
    ):
        raise SecretResolutionError("required secrets could not be resolved")
    return resolved


def run(playbook, required, arguments, *, provider=None, transient=None, snapshot=None):
    """Resolve all values, use owner-only volatile storage, and remove it on exit."""
    transient = {} if transient is None else transient
    if any(not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", key)
           or key.startswith(("ansible_", "atlas_")) or key in required
           or not isinstance(value, str) or not value
           for key, value in transient.items()):
        raise SecretConfigurationError("invalid transient secret input")
    resolved = resolve(required.values(), provider)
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
            env = environment(snapshot)
            env["ANSIBLE_LOCAL_TEMP"] = str(Path(directory) / "ansible")
            if {"recipe_host", "mysql_target_primary", "mysql_replicaset_status_host"} & transient.keys():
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
                # Bound each convergence step even when the recipe calls us in-process.
                result = process.wait(timeout=3600 if "recipe_host" in transient else None)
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


def read_targets(hosts, service=None, *, snapshot):
    # Isolate Ansible initialization and its diagnostics from the secret consumer.
    selection = ["--service", service] if service is not None else []
    result = subprocess.run(
        [bin_dir() / "python", "-m", "scripts.target", *selection, *hosts], cwd=ROOT, env=environment(snapshot),
        check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    return json.loads(result.stdout)


def guest_uuid(host, snapshot):
    return running_uuid(build(snapshot), host)


def host_steps(host, target, verified, snapshot):
    ubuntu = target["platform"] == "ubuntu"
    components = target["components"]
    if not components:
        raise OperationError(f"{host}: no configuration steps selected")
    address = target["address"]
    identity = target.get("machine_id")
    if verified is not None:
        if (ubuntu or verified.name != host or verified.address != address
                or verified.external_id != target.get("external_id")
                or getattr(verified, "mac", None) != target.get("mac")
                or (identity and str(UUID(verified.machine_id)) != identity)):
            raise ValueError("verified machine does not match the allocation")
        identity = verified.machine_id
    elif target["platform"] == "vm":
        identity = guest_uuid(host, snapshot)

    steps = []
    for batch in batches(components):
        item = component_inputs(batch, host, address, identity, ubuntu=ubuntu, mac=target.get("mac"))
        if verified is not None and "build-agent" in batch:
            item[2]["recipe_initial_build"] = "enroll"
        steps.append(item)
    return steps


def converge(*hosts, service=None, dry_run=False, verified=None):
    """Prepare every member under one lock, then finish one member at a time."""
    for host in hosts:
        check_host(host)
    snapshot = read_inventory()
    if service is not None:
        hosts = assignment_targets(snapshot.members).get(service, ())
        if not hosts:
            raise OperationError("no registered hosts for the selected service")
    targets = read_targets(hosts, service, snapshot=snapshot)
    steps = [step for host in hosts for step in host_steps(host, targets[host], verified, snapshot)]
    # Preflight the whole selection. Reuse the same provider so it can refresh
    # short-lived values before each component in a long-running recipe.
    names = [name for _, required, _ in steps for name in required.values()]
    provider = load_provider() if names else None
    resolve(names, provider)
    mode = "dry-run" if dry_run else "apply"
    if verified is None:
        for host in hosts:
            record("provision", mode, host)
    for playbook, required, values in steps:
        host = values["recipe_host"]
        arguments = ["--limit", host] + (["--check"] if dry_run else [])
        print(f"provision: {mode} {host} {values['recipe_component']}", flush=True)
        status = run(playbook, required, arguments, transient=values, provider=provider, snapshot=snapshot)
        if status:
            return status
    return 0


def main(argv=None):
    services = sorted({name for recipe in RECIPES.values() for name in recipe.selectors})
    parser = argparse.ArgumentParser(
        prog="provision", description=__doc__, allow_abbrev=False,
        usage=("%(prog)s --service NAME [--dry-run]\n"
               "       %(prog)s HOST [--dry-run]\n"
               "       %(prog)s PLAYBOOK --limit TARGET --required-secrets FILE [--prompt-secret VARIABLE] [--dry-run]"),
    )
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--service", choices=services, help="apply the selected service and shared steps in member order")
    selection.add_argument("target", nargs="?", metavar="HOST|PLAYBOOK")
    parser.add_argument("--required-secrets", type=Path)
    parser.add_argument("--limit")
    parser.add_argument("--dry-run", action="store_true", help="run the selected tasks in Ansible check mode")
    parser.add_argument("--prompt-secret", action="append", default=[], metavar="VARIABLE",
                        help="read a one-shot secret without terminal echo; never requested in a dry run")
    args = parser.parse_args(argv)
    try:
        if args.limit is None and args.required_secrets is None and not args.prompt_secret:
            hosts = () if args.service is not None else (args.target,)
            with exclusive(LOCK):
                return converge(*hosts, service=args.service, dry_run=args.dry_run)
        if (args.service is not None or not args.limit or not args.required_secrets
                or Path(args.target).suffix not in {".yml", ".yaml"}):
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
        snapshot = read_inventory()
        for server in snapshot.placements:
            if server.name in args.limit.split(","):
                record("provision", "dry-run" if args.dry_run else "apply", server.name)
        return run(Path(args.target), required, arguments, transient=transient, snapshot=snapshot)
    except (AuthenticationError, OperationError) as error:
        print(f"provision: {error}", file=sys.stderr)
        return 2
    except (SecretConfigurationError, SecretResolutionError):
        print("provision: check the required secret declarations and Atlas provider", file=sys.stderr)
        return 2
    except (OSError, EOFError, getpass.GetPassWarning):
        print("provision: check the controller environment and input", file=sys.stderr)
        return 2
    except subprocess.TimeoutExpired:
        print("provision: component timed out", file=sys.stderr)
        return 1
    except (subprocess.CalledProcessError, ValueError):
        print("provision: verify the inventory, allocation and running machine identity", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
