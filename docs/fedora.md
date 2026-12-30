# Preparing Fedora hosts

Global Registry supplies registered machines, interfaces and addresses. The
[recipe for each family](../inventories/default/recipes/) supplies construction
settings and ordered assignments. [Talos](https://github.com/alflag-org/talos) creates individual
QEMU guests and unprivileged LXC containers through the Proxmox API.
Daedalus configures the guest over SSH. Keep Proxmox nodes out of the managed guest group.

## Allocate capacity

Declare each [provider](../inventories/default/providers.py) once. A Registry
source and scope select its connection, bridge and Registry location. Each Proxmox
cluster owns its VMIDs, including container and template IDs. Names and IP
addresses must be unique across the site. Account for devices that configure
their own IP.
Choose a node, import storage, image storage and a bridge or VNet for the zone.
Register one [Proxmox API token](https://github.com/alflag-org/talos#provider-credentials)
per provider in Atlas. Scope permissions to the managed resources and operations.
Pin the release, build and checksum in the provider definition.
Verify the [Fedora signature](https://fedoraproject.org/security/) and signed
Cloud checksum before adding a generation. Keep its name and placement stable.

## Image lifecycle

Use `fedora-RELEASE-PLATFORM-amd64-YYYYMMDDHHMMSS` for new generations.
Choose the UTC timestamp once when pinning a VM or LXC build. Reuse it on
retries and choose a new one if the source or preparation changes. Existing VM
names are part of their ownership markers and must stay unchanged.

### QEMU templates

Create a placement using the reviewed image factory and add it to the
provider's `templates` tuple. A family can use the same image name on several
clusters. Give that generation a local node, storage and VMID on each cluster.
A new build needs a fresh name and VMID.
Keep older pins while guests reference them.

After controller setup, run `image-ctl status` to inspect the declared
placements and consumers. Talos verifies the target cluster, quorum and node
availability during host and image operations.
`image-ctl create fedora-45-1-4` prepares every placement of that generation.
A VM build prepares its own placement automatically.

For an upgrade, add a new generation and allocate new hosts against it. Keep
existing hosts on their original pins. Confirm Registry membership before
removing a retired generation. Keep the old image placements
until `image-ctl delete fedora-45-1-4` succeeds. Then remove the unused pins.
See the [image contract](https://github.com/alflag-org/talos/blob/master/docs/recipes.md#image-recipes)
for access requirements and recovery.

### Shared LXC templates

Run `image-ctl resolve fedora-45-lxc-amd64` to inspect the latest signed
[Linux Containers build](https://images.linuxcontainers.org/) and propose a
generation. Review and pin the four inputs in the
[provider](../inventories/default/providers.py) before publishing. When keeping
multiple generations for a release, select one with `container_generation`.
[Update both checkouts](../README.md#set-up-and-update-the-controller).
On the controller, use the full pinned name shown by `status`. The commands
below use Atlas directly and work without shell shims.

```sh
atlas check
atlas run image-ctl status
atlas run --timeout 1800 image-ctl create IMAGE
atlas run image-ctl status
```

Expect `ready` for the selected generation on every declared placement.
Repeating creation should report `UNCHANGED`. For a conflict or an orphan,
preserve the receipt and volume and inspect the Proxmox task history before
retrying. Never adopt an archive by filename alone.

The controller uses gpgv with the [Linux Containers public key](../scripts/linuxcontainers.asc)
to verify SHA256SUMS. It checks the pinned root filesystem and preparation code,
adds the first-boot service and publishes a shared archive. Preserve the
`container-images` directory under the Atlas state directory. Talos uses those
upload receipts to verify storage metadata on subsequent runs. If an upstream
build has expired before publication, resolve and review a fresh generation.
A published template can be reused without contacting the distribution.
The receipt identifies the uploaded gzip bytes. Compression libraries can
produce different gzip streams for the same tar content. Keep the original
receipt and investigate mismatches before making any storage changes.

## Build a VM or container

Use the family name for a new instance. Once the family is enabled, there is
no per-host inventory edit. Run the commands on the controller.

```sh
host-ctl create check-vm
host-ctl create check-lxc
host-ctl status check-lxc
```

Keep one site writer for shared services such as Vector. Deploy the Registry
migrations through `0004_build_names.sql` and the matching API first, then
update Talos, Daedalus and their Python
dependencies together. Keep existing agents, SSH pins and image receipts.
Complete older pending operations before switching writers. Do not run a
controller that predates build visibility rules against active builds.

Assign each [family policy](../inventories/default/builds.py) an approved,
inclusive address range within its provider and zone. The default zone is
`infra`. Families share a pool only when explicitly configured to do so.
Exclude fixed addresses, DHCP and staging networks. For a numbered template,
set `minimum_serial` to the highest number already issued in that scope,
including retired guests.
Use zero for a new sequence. A template without a serial needs only the pool.
An isolated lab network could use the following policy.

```python
lab_pool = ("192.0.2.80", "192.0.2.99")
FAMILIES = {"check-vm": Policy("qemu", scope="lab", minimum_serial=0, pool=lab_pool)}
```

A policy needs a matching family recipe, provider, registered hypervisor
(`node:NODE`), VLAN, prefix, gateway and existing management services.
Automatic creation requires an acceptance check and safe enrollment for
each workload. A second collector in one location or a duplicate Discord
bot is refused. CI runners, GameAP, replicated databases, controllers and
monitoring servers require their own enrollment or recovery procedures.

The controller prepares the pinned image on demand. Both guest types need
Proxmox VM.Console access. On a VM the controller reads cloud-init's SSH host
keys from serial0 during first boot. Leave the console free for that one-time
announcement. A new container uses the console-enabled generation and a
non-shell console. Keep HTTPS certificate validation and SSH host key
checking enabled. The controller pins the management channel's Ed25519
public key to that build. Investigate a missing or conflicting key before
retrying. Keep the operator key at `~/.ssh/infra` and its public half stable.

### Choose hostnames

Set `name_template` and `serial_scope` on the [recipe](../inventories/default/recipe.py).
The defaults are `{family}{serial:02d}` and `global`. Registry keeps the issued
hostname and family when a recipe changes. Existing guests keep their names,
including during recovery.

| Template | Example result |
| --- | --- |
| `{family}{serial}` | `app1` |
| `{location}-web-{serial:03d}` | `kng01-web-001` |
| `{provider}-{zone}-{platform}-{serial:04d}` | `kng01-pve-infra-lxc-0001` |
| `job-{timestamp}-{random:6}` | `job-20261226163000-a8f3k2` |
| `{family}` or a literal such as `gateway` | One fixed name |

A number's width is a minimum. A timestamp uses UTC, and random fields use
lowercase letters and digits. The complete name must fit in 63 characters,
start with a lowercase letter and contain only lowercase letters, digits
and interior hyphens. Keep inventory group names and names with unrelated
host-specific variables out of the template.

Each family can share a sequence across all sites (`global`) or count per
location (`location`) or Proxmox cluster (`provider`). Include the corresponding
field in the name to allow the same number at different sites. Registry skips
occupied names and keeps retired names reserved. Omitting `{serial}` and its
padded forms consumes no number.

A bare recipe key selects the family for `create` and `status`. Use `--host`
for the exact guest if its name also identifies a family. For example, with
`name_template="{family}"` on the `check-vm` recipe, use the following commands.

```sh
host-ctl create check-vm
host-ctl status --host check-vm
host-ctl status --family check-vm
```

Repeated creation of a fixed name resumes the same build or verifies the ready
guest. Retiring it permanently reserves the name. Choose a different name for
a replacement.

### Progress and recovery

The controller records the request before sending it to Registry.
VMIDs and CTIDs share a cluster-wide
namespace. Until READY, a bound guest is visible only to the current build
and its required integrations. READY records successful service, log and
monitoring checks at creation. Check the individual host for current health.
Traffic admission uses the recipe's explicit policy.

If a command is interrupted, inspect `host-ctl status FAMILY` and the
Proxmox task first. When the request had no response, repeating it on the
same controller reuses the outstanding request ID. Once you know the guest
name, use it to resume, for example:

```sh
host-ctl status --host check-lxc01
host-ctl create --host check-lxc01
```

The `--host` form requires an existing build. On a completed guest it only
verifies the deployment. Use `provision HOST` for changes. A family request
with a variable name can allocate a new guest after success. Never clear
request files or reuse a slot to bypass an unresolved provider operation.
Wait for an abandoned execution lease to expire, keep the original recipe
and image pin available and reconcile uncertain external enrollments first.

## Operate a registered LXC

Use the registered host name.
For example, inspect a container before deciding whether to change its state.

```sh
atlas run host-ctl status runner03
```

Compare the JSON result with the expected node, CTID, IP, MAC and root disk.
Resolve pending changes or ownership conflicts in Proxmox first. Migrated
Fedora containers can use these operations without their original archives.
Keep the local node and storage placement in inventory accurate.

Drain the service separately before `host-ctl stop HOST`. For example,
wait for a runner to finish its current job. Shutdown is graceful and
never falls back to a forced stop. Use `host-ctl start HOST` to start it.
Repeating either command in the desired state leaves the guest unchanged.
Check status and verify the application separately. Power operations do
not run provisioning, change autostart or control traffic membership.

### Retire a container created by Daedalus

Obtain approval and preserve required backups before removal. Confirm that
the registration is complete, retain the original
creation settings through retirement. Stop the guest and verify its identity
and stopped state. Run `host-ctl delete HOST` only for the intended guest.
This permanently removes its dedicated root disk and releases its Registry
allocation. Containers without a matching creation record, including imported
guests, cannot be deleted through this command.

Talos refuses snapshots, protection, extra disks and shared root volumes.
If interrupted, inspect the provider task and Registry deletion marker before
retrying with the same inputs. Preserve the reservation until disk removal
and service cleanup are confirmed. Check the guest, disk, interface and
address are absent, and verify the shared template remains ready with
`image-ctl status`. Leave its upload receipt in place.

## Stage an LXC replacement

Add one `LXCReplacement` to `STAGING` in [placements](../inventories/default/placements.py).
Use the current name of an Ubuntu container or an imported Fedora VM with a
[container recipe](../inventories/default/recipes/__init__.py). Keep a VM
replacement on its source cluster. Reserve a distinct CTID and temporary IP.
Publish the shared template and run `host-ctl stage <source>-next`.
Staging creates only the OS volume. Attach and verify any dedicated data
volume on the replacement before transferring data.

The replacement installs OpenSSH and authorizes the operator key for `ops`.
Root login and password authentication are disabled.
Verify the SSH host key independently before connecting. Staging leaves
autostart disabled and the existing guest online. The staging allocation
is separate from production Ansible groups, DNS publication and monitoring.
If creation is interrupted, inspect the task, archive and guest before retrying.
Handle service state, identity transfer and cutover separately.

Before reusing the production identity, stop the source and disable its
autostart. Keep its disks for rollback. Remove the staging entry, bind the
production address and name to the replacement, verify the new SSH host key
and update the Registry source ID and interface MAC. An imported member's
Registry platform selects its family recipe independently of other members.
Create the Zabbix group before restoring the original agent PSK with its
required ownership. Check service recovery before enabling autostart. Reconcile writes before switching back to an older copy.

## Disk placement

Choose `root_storage` independently of the VM template or keep the template's
storage by default. The provider supplies boot disk settings for the chosen
store. A VM profile can override `boot_disk` and supply an ordered tuple of additional
[`Disk` definitions](../inventories/default/placements.py). See the
[collector](../inventories/default/recipes/log.py) for an OS volume and a
retained ext4 filesystem on a separate storage tier. Container profiles
accept Proxmox-managed `MountPoint` entries through `container(..., mounts=...)`.

A build records the Proxmox volume IDs and pins device identities before use.
For a new VM data disk the controller records the intended filesystem UUID
before formatting. If the write is interrupted, verify the volume and UUID
before proceeding. Resuming never retries formatting a recorded filesystem.
Existing, shared or retained volumes require separate retirement decisions.
A recipe edit does not move data or resize an existing filesystem.

## Global Registry

Configure a [Cloudflare Access service token](https://github.com/alflag-org/global-registry/blob/master/docs/deployment.md#machine-access)
in Atlas with `global_registry.access_client_id` and
`global_registry.access_client_secret`. Both the operator reading inventory and
the controller validating its inventory need access. Check membership with
`ansible-inventory --graph` before deploying the controller. Confirm that
production resolvers and the controller itself are present.

Use the existing device, VM, interface and IP address records. Set
`source_scope` to the configured cluster for `proxmox` records and use
`qemu:VMID` or `lxc:CTID` as the source ID. Physical machines use `smbios`,
their configured hardware scope and their UUID. Attach one assigned IPv4
address to the managed interface.
For a Fedora container, record its MAC on that interface. Managed builds select
the family stored in Registry. Imported guests without a build record still
require a numeric suffix and a matching family. Incomplete or ambiguous
addresses on managed machines stop
inventory resolution. Each `provision` run uses the same resolved hosts and
networks for preflight and every Ansible component.

Use the location slug configured on the provider. Register a unique VLAN name
within that location and link its IPv4 prefix to the VLAN. A routed VLAN
needs one assigned gateway IP on that prefix. Set the IP description to
`Default gateway for NAME (VLAN VID).` using the exact VLAN name and numeric
ID. Keep the description in sync when renaming or renumbering a VLAN.
The controller rejects missing or ambiguous gateways without guessing an
address. Ansible and Talos use the same prefix, gateway and VLAN ID.

Register the exact network prefix in the correct location before creating a VM.
The [controller](../scripts/builds.py) reserves the IP before cloning and
binds the verified VM UUID or container MAC before configuration. Reconcile imported
assets before enabling VM lifecycle operations. A recipe match alone cannot
authorize removal.

Keep the Registry build record and its inventory markers intact. Older
allocations use [description markers](../scripts/global_registry.py) for ownership and deletion. After an interrupted write, inspect
the audit log and the live guest before retrying. A pending deletion can resume
from the detached IP when the VM record has already been removed. A missing
guest without recorded deletion intent requires investigation.

## Define a family recipe

Define one `RECIPE` per [family module](../inventories/default/recipes/).
Replace hyphens in the family key with underscores for the module name.
For example, the `game-node` family uses [game_node.py](../inventories/default/recipes/game_node.py).
Include the module in the [rollout order](../inventories/default/recipes/__init__.py).
List [assignments](../inventories/default/assignments/) in apply order.
Declare the host roles each family needs, including any prerequisites for
later steps. For example, put the operator account before Atlas and select
the QEMU agent only on VMs. Select SSH and resolver policy in the recipe.
Set policy details in inventory variables. Keep dedicated CI, database and
monitoring hosts separate.

`--service` selects one named assignment and keeps all unnamed assignments
in order. A group-only assignment such as `mysql-shared` selects hosts for
an explicit playbook. A routine run for that name applies only shared steps.
The [host playbook](../playbooks/components/host.yml) runs consecutive roles
without secrets together. Each service playbook starts a separate invocation.
The [bootstrap playbook](../playbooks/bootstrap.yml) limits host roles to
initial setup. [Site-wide convergence](../playbooks/site.yml) also runs
the [cleanup operation](../playbooks/operations/resource-cleanup.yml).
Routine recipe runs skip that operation.

[The Talos lifecycle](https://github.com/alflag-org/talos/blob/master/docs/recipes.md#host-lifecycle)
applies to managed VMs and new containers. Assign traffic bindings in `routes`. The `create`
operation calls the same configuration path as a full host run, then verifies
the assignments before monitoring and any initial admission. Running `provision`
alone leaves traffic membership and power state unchanged.

The [DNS service](../inventories/default/assignments/dns.py) selects the SOA check
and its zone. Pass `probe_zone` to `dns_assignment` for a different zone.
The managed Zabbix assignment requires a monitoring adapter. The dedicated
[log collector](logging.md) uses a separate enrollment play after local
collection starts. For a replacement VM
with an existing agent identity, restore the original PSK before convergence and use `ZABBIX_RESTORED_AGENT`
on a standby guest. See the
[Talos adapter contract](https://github.com/alflag-org/talos/blob/master/docs/recipes.md)
for ownership and recovery rules. Daedalus supplies the VM allocation hook.

## Reapply configuration

```sh
provision --service app --dry-run
provision app01 --dry-run
```

Omit `--dry-run` to apply the recipe. Service runs complete one member at
a time. Use individual host runs for staged rollouts with manual verification
between members. A VM `create` configures the selected machine and
refreshes the receiver's list of registered senders for a new Vector agent.
All three paths use the same lock and configuration function. For a VM,
manual convergence uses the provider token to verify a running guest and
read its SMBIOS UUID. LXC uses the registered MAC. Physical machines use the
reserved UUID. Each Ansible invocation checks the target identity before
applying the selected steps.

Manual convergence leaves power, allocation, enrollment and traffic unchanged.
It can restart managed services. Withdraw traffic with `host-ctl out` first
when the change requires maintenance.

## VM maintenance and removal

```sh
host-ctl out worker01
host-ctl stop worker01
host-ctl start worker01
host-ctl in worker01
```

Withdrawal covers every declared service and waits for drain. Starting a VM
keeps it out of service. Repeating `create` preserves a deliberate withdrawal
and never starts a stopped guest.

Arrange any required backups separately before running `host-ctl delete worker01`.
The command does not create or check backups. It verifies the Registry allocation
against the live VM before draining services, stops the VM and records deletion
intent. It removes the guest, confirms absence, unregisters monitoring and
releases the Registry records, with the IP address last.
Restore application data separately.

## Preinstalled physical machines

Register a device in the cluster scope with source `smbios` and the verified
SMBIOS UUID as source ID. Select the physical machine profile in its recipe. Require the
same operator and verified SSH key. Use `provision HOST` for configuration. Hosts with traffic bindings support
`host-ctl in HOST` and `host-ctl out HOST`.

## Replace a service

Retain the old Ubuntu assignment and data during verification. Move one service
at a time. If acceptance fails, route traffic back to the previous guest and
inspect any writes before resuming. Retire resources only after accepting the
new service and its backups. Removing an allocation never destroys a VM.

Set up the controller from a separate operator host with the
[controller playbook](../playbooks/operations/deploy-controller.yml). Its VM
allocation reserves the address, VMID and image in the inventory. The controller
is excluded from `host-ctl` to prevent it from powering itself off. The Fedora
host playbook also excludes the controller from routine host runs.

Use the [database operations](mysql-platform.md) for MySQL and Router clients.

The [Zabbix recovery recipe](zabbix.md#stage-a-fedora-replacement) prepares a
standby VM. The active server recipe requires a verified restored database and
the existing agent identity before starting services.
