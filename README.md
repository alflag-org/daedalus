# Daedalus

Daedalus provides Atlas commands for infrastructure operations.
`provision` applies a service recipe
to existing hosts. `host-ctl` and `image-ctl` use the [Talos library](https://github.com/alflag-org/talos)
to manage hosts and images. `mysql-ctl` uses [Themis](https://github.com/alflag-org/themis)
for [ReplicaSet operations](docs/mysql-platform.md#change-the-primary).
All commands use [Global Registry](docs/fedora.md#global-registry) for host
membership and network data. The [Python inventory](inventories/default/)
selects the recipe for each member.

## Set up

Start in the Daedalus repository. Setup imports Talos and Themis from
sibling checkouts. Skip any clones that already exist.

```bash
git clone https://github.com/alflag-org/talos.git ../talos
git clone https://github.com/alflag-org/themis.git ../themis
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

## Set up and update the controller

Run [controller setup](playbooks/operations/deploy-controller.yml) from a
separate operator host for the initial install or to migrate an archive-based
controller. The operator needs Git read access to Daedalus, Talos, Themis and Atlas.
Finish active operations first.

```sh
ansible-playbook playbooks/operations/deploy-controller.yml --limit control01
```

Setup clones missing repositories, installs dependencies and checks the
inventory and commands before activating the Atlas registration. It leaves
existing checkouts at their current revisions and requires clean `master`
branches tracking `origin/master`. Atlas runs Daedalus directly from its
checkout and imports Talos and Themis through editable installations.

For routine changes, log in as the operator on `control01` and update each
affected repository between operations. Pull compatible changes together
before starting another command.

```sh
cd /opt/talos && git pull &&
cd /opt/themis && git pull &&
cd /opt/daedalus && git pull
```

The next command reads the updated sources. Each checkout allows only
fast-forward pulls. If any pull fails, resolve the checkout state before
resuming operations. Use `git rev-parse HEAD` in each directory to identify
the running revisions.

After changes to Python dependencies, package layout, Ansible collections,
command names or [runtime settings](manifest.yml), rerun controller setup
from the updated operator checkout. It resolves Atlas master once per run.
Keep a single Daedalus registration in Atlas. Do not also register a copy
under `$ATLAS_HOME/packages`.

## New guests

Choose a [host family](inventories/default/recipes/) and declare the new
[VM placement](docs/fedora.md#vm-allocation) or
[LXC placement](docs/fedora.md#create-a-new-lxc). Registry supplies existing
hosts. For LXC, publish the template first and verify SSH access before
applying the family recipe with `provision HOST`.

## Configure a service or one member

Put the Atlas shims on `PATH`, configure the Atlas secret provider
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
Talos runs the [host lifecycle](https://github.com/alflag-org/talos/blob/master/docs/recipes.md#host-lifecycle) for managed VMs. Inspect `recipe_family`
and `recipe_components` with `inventories/default/hosts.py --host app01`.
Read `recipe.apply` for each step's Ansible role or playbook in execution
order. A `null` service means a shared step. The same output shows VM settings,
host flags, the assigned network and memberships for separate operations
in `recipe.groups_only`. The controller has inventory assignments but an
empty apply list. Use `recipe.controller_setup` for its setup playbook.
This lookup only reads Registry.

- `provision app01 --dry-run` selects the complete recipe on one registered host.
- `provision --service app --dry-run` selects that service and the unnamed
  assignments on each matching host, in recipe order.
- A service with only inventory groups selects targets for explicit playbooks.
  Selecting it by name runs only the shared host steps.

Use `provision --help` to list available service names.
A service run holds one lock, checks the selected inventory and resolves all
declared secrets before starting the first component. Adjacent host roles
without secrets run together. Each service playbook receives only its own
inputs. Members run one at a time in recipe order, then by host name. The first
failure stops the run and leaves completed changes in place. Use individual
host runs when changes require traffic withdrawal or a health check between
members.

A dry run uses Ansible check mode with the same selection and identity checks.
The command reports the selected components and exit status. Raw output,
diffs and task results stay private. A successful dry run can include skipped tasks or pending changes.
Verify service behavior after applying.

[Fedora recipes](docs/fedora.md) use the deployed Talos allocation. Existing
Ubuntu hosts use their inventory assignments, including the enrolled agent.
Routine runs leave controller setup, Atlas Cluster, shared MySQL and Router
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

Review [network assignments in Global Registry](docs/fedora.md#global-registry)
alongside the [family recipes](inventories/default/recipes/). Keep application settings in Ansible group and host variables.

Use `host-ctl ACTION HOST` for a declared [Fedora host](docs/fedora.md).
The Registry source and scope select the [provider](inventories/default/providers.py).
The family recipe supplies assignments and initial membership.
Use `image-ctl status` to inspect image placements and consumers. Publish a
[shared LXC template](docs/fedora.md#shared-lxc-templates) with `image-ctl create IMAGE`
before using `host-ctl create HOST` for a planned container. Inspect a
[registered LXC](docs/fedora.md#operate-a-registered-lxc) with
`host-ctl status HOST` before power operations or retirement. Mutating
commands take effect immediately. Controller setup tests startup with
`--help` and leaves guests and images unchanged.

The [DNS guide](docs/dns.md) covers inventory-generated records, static records
for unmanaged devices and services, optional reverse records, and DNS convergence.

The [logging guide](docs/logging.md) covers the Vector receiver, logging
certificates, staged rollout and archive enrollment.

The [monitoring guide](docs/zabbix.md) covers the dedicated private Zabbix VM,
explicit agent enrollment, API configuration, and rebuilding after data loss.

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
