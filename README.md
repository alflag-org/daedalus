# Daedalus

Daedalus provides three Atlas commands. `provision` applies a service recipe
to existing hosts. `host-ctl` and `image-ctl` use the [Talos library](https://github.com/alflag-org/talos)
to manage hosts and images. All three use [Global Registry](docs/fedora.md#global-registry) for host
membership and the [Python inventory](inventories/default/) for recipes.

## Set up

```bash
mise install
mise run setup
mise run check
```

CI uses the same setup and validation tasks. Unit tests cover custom program logic
with synthetic data. Verify Ansible changes and deployed behavior separately.
Activate `.venv` before invoking Ansible tools directly so the
[dynamic inventory](inventories/default/hosts.py) uses the project interpreter.
Configure Registry access before running `ansible-inventory --graph`. It reads
Registry without contacting managed hosts. Local validation and command help
work offline.

## New guests

Choose a [host family](inventories/default/recipes/) and declare the new
[VM placement](docs/fedora.md#vm-allocation) for creation. Registry supplies
existing hosts. A planned VM joins routine configuration after registration.

## Configure a service or one member

Use the [controller deployment](playbooks/operations/deploy-controller.yml)
to install the release and its dependencies in one Atlas Python environment. Put the Atlas shims on `PATH`, configure the Atlas secret provider
and verify the SSH host key for each inventory address before recording it
in the operator's `known_hosts`. Ubuntu hosts also require verified keys.

```sh
provision --service dns-recursive --dry-run
provision --service dns-recursive
```

To find a [family recipe](inventories/default/recipes/), remove the trailing
digits from the registered host name and replace hyphens with underscores.
For example, `app01` and `app02` both use [app.py](inventories/default/recipes/app.py).
The recipe lists machine settings and ordered [assignments](inventories/default/assignments/).
Talos runs the same [host lifecycle](https://github.com/alflag-org/talos/blob/master/docs/recipes.md#host-lifecycle) for every family. Inspect `recipe_family`
and `recipe_components` with `inventories/default/hosts.py --host app01`.

- `provision app01 --dry-run` selects the complete recipe on one registered host.
- `provision --service app --dry-run` selects just that service on each matching
  host. Foundation and unnamed assignments still run once.
- A service with only inventory groups selects targets for explicit playbooks.
  Selecting it by name runs only the shared host steps.

Use `provision --help` to list available service names.
A service run holds one lock, checks the selected inventory and resolves all
declared secrets before starting the first component. Each component receives
only its own inputs. Members run one at a time in recipe order, then by host name. The first
failure stops the run and leaves completed changes in place. Use individual
host runs when changes require traffic withdrawal or a health check between
members.

A dry run uses Ansible check mode with the same selection and identity checks.
The command reports the selected components and exit status. Raw output,
diffs and task results stay private. A successful dry run can include skipped tasks or pending changes.
Verify service behavior after applying.

[Fedora recipes](docs/fedora.md) use the deployed Talos allocation. Existing
Ubuntu hosts use their inventory assignments, including the enrolled agent.
Routine runs leave controller releases, Atlas Cluster, shared MySQL and Router
operations, GameAP Panel, enrollment and resource retirement to their explicit
playbooks. For example, `--service mysql-shared` prepares the hosts and
restores their existing agents. Use the [database workflow](docs/mysql-platform.md)
to configure the ReplicaSet.

## Run an explicit operation

Select a [playbook](playbooks/), limit and [secret declaration](inventories/default/secret-requirements/).
Use `none.yml` for operations without secrets. For example, inspect the scope of
a DNS change and then apply it from the reviewed release.

```sh
provision playbooks/components/services/dns.yml --limit svc_dns_recursive --required-secrets inventories/default/secret-requirements/none.yml --dry-run
provision playbooks/components/services/dns.yml --limit svc_dns_recursive --required-secrets inventories/default/secret-requirements/none.yml
```

An explicit playbook controls its own targets and effects. Use a service or host
for routine configuration. One-shot prompts are disabled during dry runs.

The [GameAP guide](docs/gameap.md) explains enrollment and recovery decisions.

The [GitHub Actions Runner guide](docs/github-runner.md) covers isolated CI VMs,
explicit registration and removal, and operational verification.

Simple foreground applications can use the shared
[application service component](roles/components/application_service/). Services
prepare their executable and configuration before that component enables their
systemd instances. Processes requiring special systemd behavior use dedicated units.
Removing an assignment retains deployed resources; retire them explicitly through
resource cleanup. The [yomiage guide](docs/yomiage.md) covers its configuration
and operational prerequisites.

The [database guide](docs/mysql-platform.md) explains topology and recovery
considerations. The [cleanup playbook](playbooks/operations/resource-cleanup.yml)
applies declared retired-resource removals; inspect the inventory declarations
before running it. Removing a host from inventory does not destroy the machine.

The controller resolves Atlas master once per run and installs the
[Talos revision pinned by the release](requirements-ansible.txt). The controller
needs Git and read access to both repositories. Review [network assignments](inventories/default/network.py)
alongside the [service recipes](inventories/default/recipes/). Keep application settings in Ansible group and host variables.

Use `host-ctl ACTION HOST` for a declared [Fedora host](docs/fedora.md).
The Registry source and scope select the [provider](inventories/default/providers.py).
The family recipe supplies assignments and initial membership.
Use `image-ctl status` to inspect image placements and consumers. Mutating
commands take effect immediately. Controller deployment tests startup with
`--help` and leaves hosts and images unchanged.

The [DNS guide](docs/dns.md) covers inventory-generated records, static records
for unmanaged devices and services, optional reverse records, and DNS convergence.

The [monitoring guide](docs/zabbix.md) covers the dedicated private Zabbix VM,
explicit agent enrollment, API configuration, and rebuilding after data loss.

Run [controller deployment](playbooks/operations/deploy-controller.yml) from
the reviewed checkout with the source archive and its SHA-256. The digest
selects the release directory. Reusing the same archive selects the same
directory. Deployment rejects an existing directory with a missing or mismatched
digest. It installs the dependencies and verifies command startup before activating
the registration. Bootstrap preserves an existing controller registration.
The controller uses the runtime in [manifest.yml](manifest.yml) for its single
inline registration. Do not also install it under `$ATLAS_HOME/packages` or
retain a second program exporting any of its commands. Deploy this release before
running broader controller convergence. During cutover, finish active operations
and stop using earlier releases before switching registrations. Keep the
previous archive for rollback. Redeploy it with its pinned dependencies to
roll back the shared Python environment and registration together. The lifecycle lock is shared by
the three commands in this release under `$ATLAS_VAR_DIR/daedalus.lock`.

The [Atlas Cluster playbook](playbooks/components/atlas-cluster.yml) prepares the
inventory-managed Linux peers without enrolling them. The separate
[enrollment playbook](playbooks/operations/atlas-cluster-enroll.yml) initializes
the selected Cluster and joins prepared peers. Include the configured bootstrap
host in the operation's explicit target limit. That host supplies the initial shared
credential; peers have equal roles. The
[verification playbook](playbooks/operations/atlas-cluster-verify.yml) checks each
selected peer's observations against current inventory membership. Existing credentials and membership
in another Cluster are never replaced automatically. See the
[Atlas operator reference](https://github.com/alflag-org/atlas/blob/master/docs/reference.rst#cluster-membership)
for membership semantics and network requirements.
