"""Check secret serialization and child ownership without starting Ansible or Atlas."""

from contextlib import redirect_stderr, redirect_stdout
import io
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import yaml

from atlas_core.secrets import SecretConfigurationError, SecretResolutionError
from commands import provision
from talos import VerifiedHost, exclusive, OperationError
from inventories.default.assignments import Assignment, OS_BASE
from inventories.default.placements import Placement, physical, ubuntu
from inventories.default.providers import PROVIDERS, Cluster, provider_index
from inventories.default.recipe import Recipe
from scripts.global_registry import Snapshot


class SecretExecutionTests(unittest.TestCase):
    def test_declarations_accept_mapping_and_reject_duplicate_or_reserved_variables(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'required.yml'
            path.write_text('required_secrets:\n  password: fixture.secret\n')
            self.assertEqual(provision.declarations(path), {'password': 'fixture.secret'})
            for content in (
                'required_secrets:\n  password: fixture.secret\n  password: other.secret\n',
                'required_secrets:\n  ansible_connection: fixture.secret\n',
            ):
                with self.subTest(content=content):
                    path.write_text(content)
                    with self.assertRaises(SecretConfigurationError):
                        provision.declarations(path)

    def test_run_serializes_literal_secrets_privately_and_preserves_child_exit_status(self):
        literal = "{{ lookup('pipe', 'false') }}\nsynthetic-secret"
        provider = Mock(get_many=Mock(return_value={'fixture.secret': literal}))
        child = Mock()
        child.wait.return_value = 2
        with tempfile.TemporaryDirectory() as directory:
            paths = []

            def spawn(argv, **options):
                path = Path(argv[-1][1:])
                paths.append(path)
                document = yaml.compose(path.read_text())
                self.assertEqual(
                    {key.value: (value.tag, value.value) for key, value in document.value},
                    {'password': ('!unsafe', literal), 'setup_url': ('!unsafe', 'one-shot {{ literal }}')},
                )
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
                self.assertEqual(argv[0], '/synthetic-venv/bin/python')
                self.assertIn('/synthetic-venv/bin/ansible-playbook', argv)
                self.assertNotIn(literal, repr(argv) + repr(options['env']))
                self.assertNotIn('untrusted', repr(options['env']))
                self.assertEqual(options['stdout'], subprocess.DEVNULL)
                self.assertEqual(options['stderr'], subprocess.DEVNULL)
                return child

            def stop(process):
                self.assertIs(process, child)
                self.assertTrue(paths[0].exists())

            output = io.StringIO()
            with patch.object(provision, 'get_run_directory', return_value=None), patch.object(
                provision, 'temporary_run_directory', side_effect=lambda: tempfile.TemporaryDirectory(dir=directory)
            ), patch.object(provision.subprocess, 'Popen', side_effect=spawn), patch.object(
                provision, '_stop', side_effect=stop
            ) as stopped, patch.object(provision, 'load_provider', return_value=provider), patch.dict(os.environ, {
                'ATLAS_ENVIRONMENT': '/synthetic-venv', 'ANSIBLE_CALLBACK_PLUGINS': 'untrusted',
            }), redirect_stdout(output), redirect_stderr(output):
                result = provision.run(
                    Path('unused'), {'password': 'fixture.secret'}, [],
                    transient={'setup_url': 'one-shot {{ literal }}'},
                )
            self.assertEqual(result, 2)
            self.assertNotIn(literal, output.getvalue())
            self.assertIn('status 2', output.getvalue())
            stopped.assert_called_once()
            self.assertFalse(paths[0].parent.exists())

    def test_unresolved_secrets_and_invalid_transient_inputs_never_start_a_child(self):
        with patch.object(provision.subprocess, 'Popen') as spawn:
            with patch.object(provision, 'load_provider') as provider, self.assertRaises(SecretResolutionError):
                provider.return_value.get_many.return_value = {}
                provision.run(Path('unused'), {'password': 'fixture.secret'}, [])
            for transient in ({'password': 'one-shot'}, {'ansible_connection': 'local'}, {'setup_url': ''}):
                with self.subTest(transient=transient), self.assertRaises(SecretConfigurationError):
                    provision.run(Path('unused'), {'password': 'fixture.secret'}, [], transient=transient)
            spawn.assert_not_called()

    def test_signal_during_spawn_stops_owned_child_before_removing_secret_file(self):
        child = Mock()
        paths = []

        def spawn(argv, **options):
            paths.append(Path(argv[-1][1:]))
            signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)
            return child

        def stop(process):
            self.assertIs(process, child)
            self.assertTrue(paths[0].exists())

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(provision, 'get_run_directory', return_value=None), patch.object(
                provision, 'temporary_run_directory', side_effect=lambda: tempfile.TemporaryDirectory(dir=directory)
            ), patch.object(provision.subprocess, 'Popen', side_effect=spawn), patch.object(
                provision, '_stop', side_effect=stop
            ) as stopped:
                with self.assertRaises(SystemExit) as error:
                    provision.run(Path('unused'), {}, [])
            self.assertEqual(error.exception.code, 143)
            stopped.assert_called_once_with(child)
            self.assertFalse(paths[0].parent.exists())

    def test_stop_escalates_for_surviving_descendants_after_leader_exit(self):
        child = Mock(pid=12345)
        with patch.object(provision.os, 'killpg') as kill:
            provision._stop(child)
        self.assertEqual(kill.call_args_list, [
            call(child.pid, signal.SIGTERM), call(child.pid, signal.SIGKILL),
        ])

    @patch.object(provision, "read_inventory", return_value=Snapshot([], {}, {}, {}))
    def test_dry_run_does_not_prompt_for_one_shot_credentials(self, placements):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'required.yml'
            path.write_text('required_secrets: {}\n')
            with patch.object(provision.getpass, 'getpass') as prompt, patch.object(
                provision, 'run', return_value=0,
            ) as run:
                self.assertEqual(provision.main([
                    'operation.yml', '--limit', 'fixture', '--required-secrets', str(path),
                    '--dry-run', '--prompt-secret', 'setup_url',
                ]), 0)
            prompt.assert_not_called()
            self.assertEqual(run.call_args.args[2], ['--limit', 'fixture', '--check'])
            self.assertEqual(run.call_args.kwargs['transient'], {})


class RecipeTargetTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(PROVIDERS, clear=True))
        self.read = self.enterContext(patch.object(provision, "read_inventory", return_value=Snapshot([], {}, {}, {})))
        self.enterContext(patch.object(provision, "LOCK", Path(directory) / "operation.lock"))

    def test_empty_service_cannot_fall_back_to_an_inherited_inventory(self):
        recipe = Recipe(machine=ubuntu, assignments=(OS_BASE, Assignment("workers", ("applications",)),))
        with patch.dict(provision.RECIPES, {"worker": recipe}), patch.dict(
            os.environ, {provision.SNAPSHOT: "untrusted"}
        ), patch.object(provision, "read_targets") as read, redirect_stderr(io.StringIO()):
            self.assertEqual(provision.main(["--service", "workers"]), 2)
            read.assert_not_called()
            exported = provision.environment(self.read.return_value)[provision.SNAPSHOT]
            self.assertEqual(Snapshot.load(exported), self.read.return_value)

    def test_manual_run_refuses_an_active_recipe_before_resolving_anything(self):
        with exclusive(provision.LOCK), patch.object(provision, "read_targets") as read, redirect_stderr(io.StringIO()):
            self.assertEqual(provision.main(["worker"]), 2)
        read.assert_not_called()

    def test_membership_only_selection_does_not_report_a_successful_apply(self):
        with self.assertRaisesRegex(OperationError, "no configuration steps"):
            provision.host_steps("worker", dict(platform="vm", components=[]), None, self.read.return_value)

    def test_component_rejects_patterns_and_unbound_targets(self):
        identity = "92bd45a2-b69d-4a1f-8fc9-09eeafdd14f6"
        for target, address, uid in (
            ("all", "192.0.2.5", identity),
            ("vm:other", "192.0.2.5", identity),
            ("vm", "192.0.2.0/24", identity),
            ("vm", "192.0.2.5", None),
        ):
            with self.subTest(target=target, address=address, uid=uid), self.assertRaises(ValueError):
                provision.component_inputs(("os-base",), target, address, uid)

    def test_component_resolves_owned_paths_and_target_from_any_working_directory(self):
        identity = "92bd45a2-b69d-4a1f-8fc9-09eeafdd14f6"
        playbook, secrets, values = provision.component_inputs(("monitoring",), "vm", "192.0.2.5", identity)
        self.assertTrue(playbook.is_absolute() and playbook.is_file())
        self.assertTrue(secrets)
        self.assertEqual(values["recipe_machine_id"], identity)

    def test_adjacent_roles_share_one_invocation_without_crossing_a_secret_boundary(self):
        target = dict(platform="ubuntu", address="192.0.2.1", components=[
            "operator", "ssh-server", "monitoring", "yomiage", "systemd-resolved",
        ])
        steps = provision.host_steps("worker", target, None, self.read.return_value)
        self.assertEqual([values["recipe_component"] for _, _, values in steps],
                         ["operator,ssh-server", "monitoring", "yomiage", "systemd-resolved"])
        first, agent, app, last = (required for _, required, _ in steps)
        self.assertFalse(first or last)
        self.assertTrue(agent and app and agent.keys().isdisjoint(app))

    def test_missing_late_secret_stops_before_host_roles_without_printing_values(self):
        target = {"platform": "ubuntu", "address": "192.0.2.1", "components": ["os-base", "monitoring"]}
        output = io.StringIO()
        with patch.object(provision, "read_targets", return_value={"worker": target}), patch.object(
            provision, "load_provider"
        ) as provider, patch.object(provision, "run") as run, redirect_stderr(output):
            provider.return_value.get_many.return_value = {"unrelated": "private"}
            self.assertEqual(provision.main(["worker"]), 2)
        run.assert_not_called()
        self.assertNotIn("private", output.getvalue())

    def test_failed_refresh_after_preflight_does_not_start_with_stale_inputs(self):
        target = {"platform": "ubuntu", "address": "192.0.2.1", "components": ["yomiage"]}
        provider = Mock()

        def read(names):
            provider.get_many.side_effect = SecretResolutionError("refresh failed")
            return dict.fromkeys(names, "preflight-only")

        provider.get_many.side_effect = read
        with patch.object(provision, "read_targets", return_value={"worker": target}), patch.object(
            provision, "load_provider", return_value=provider
        ) as load, patch.object(provision.subprocess, "Popen") as spawn, redirect_stdout(io.StringIO()):
            with self.assertRaises(SecretResolutionError):
                provision.converge("worker")
        load.assert_called_once_with()
        spawn.assert_not_called()

    def test_manual_vm_reuses_one_live_uuid_and_stops_at_first_failed_component(self):
        target = {"platform": "vm", "address": "192.0.2.1", "components": ["os-base", "operator", "dns-recursive", "applications"]}
        identity = "92bd45a2-b69d-4a1f-8fc9-09eeafdd14f6"
        with patch.object(provision, "read_targets", return_value={"worker": target}), patch.object(
            provision, "guest_uuid", return_value=identity
        ) as observe, patch.object(provision, "run", side_effect=[0, 4]) as run, redirect_stdout(io.StringIO()):
            self.assertEqual(provision.main(["worker", "--dry-run"]), 4)
        observe.assert_called_once_with("worker", self.read.return_value)
        steps = [step.kwargs["transient"] for step in run.call_args_list]
        self.assertEqual([step["recipe_component"] for step in steps], ["os-base,operator", "dns-recursive"])
        for step, invocation in zip(steps, run.call_args_list):
            self.assertEqual(step["recipe_machine_id"], identity)
            self.assertEqual(invocation.args[2], ["--limit", "worker", "--check"])

    def test_service_prepares_all_members_then_stops_before_the_next_member_on_failure(self):
        recipe = Recipe(machine=ubuntu, assignments=(OS_BASE, Assignment("workers", ("applications",)),))
        provider = Cluster(alias="lab", cluster="demo", location="lab", url="https://lab.example", bridge="vmbr0")
        self.enterContext(patch.dict(PROVIDERS, provider_index(provider)))
        self.read.return_value = Snapshot([
            Placement("worker01", "192.0.2.1", 110, scope="demo"),
            Placement("worker02", "192.0.2.2", 111, scope="demo"),
        ], {"lab": {}}, {}, {})
        targets = {
            host.name: dict(platform="ubuntu", address=host.address, components=recipe.components)
            for host in self.read.return_value.placements
        }
        with patch.dict(provision.RECIPES, {"worker": recipe}), patch.object(
            provision, "read_targets", return_value=targets
        ), patch.object(provision, "run") as run, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            with patch.dict(targets["worker02"], address="invalid"):
                self.assertEqual(provision.main(["--service", "workers"]), 2)
            run.assert_not_called()
            run.side_effect = [0, 4]
            self.assertEqual(provision.main(["--service", "workers"]), 4)
            self.assertEqual([step.args[2] for step in run.call_args_list], [["--limit", "worker01"]] * 2)
            run.reset_mock()
            run.side_effect = None
            run.return_value = 0
            self.assertEqual(provision.main(["--service", "workers"]), 0)
            self.assertEqual([(step.kwargs["transient"]["recipe_host"], step.kwargs["transient"]["recipe_component"])
                              for step in run.call_args_list],
                             [("worker01", "os-base"), ("worker01", "applications"),
                              ("worker02", "os-base"), ("worker02", "applications")])

    def test_site_hook_rejects_drift_and_stops_on_component_failure_under_existing_lock(self):
        uid = "92bd45a2-b69d-4a1f-8fc9-09eeafdd14f6"
        target = {"platform": "physical", "address": "192.0.2.1", "components": ["os-base", "applications"],
                  "machine_id": uid, "external_id": f"physical/{uid}"}
        recipe = Recipe(machine=physical, assignments=(OS_BASE, Assignment("workers", ("applications",)),))
        with exclusive(provision.LOCK), patch.object(provision, "read_targets", return_value={"worker": target}), patch.object(
            provision, "run", side_effect=[0, 4]
        ) as run, redirect_stdout(io.StringIO()):
            for address, identity in [("192.0.2.2", uid), ("192.0.2.1", "369bd7e1-ac09-49d0-b27b-cb3241ea36aa")]:
                with self.assertRaises(ValueError):
                    recipe.configure(VerifiedHost("worker", address, identity, f"physical/{uid}"))
            with self.assertRaises(ValueError):
                recipe.configure(VerifiedHost("worker", "192.0.2.1", uid, f"other/{uid}"))
            run.assert_not_called()
            with self.assertRaises(OperationError):
                recipe.configure(VerifiedHost("worker", "192.0.2.1", uid, f"physical/{uid}"))
        self.assertEqual([call.kwargs["transient"]["recipe_component"] for call in run.call_args_list],
                         ["os-base", "applications"])
