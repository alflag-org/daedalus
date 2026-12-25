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
existing hosts on their original pins. After retiring the old hosts, remove
their plans, confirm Registry membership and update the controller checkout. Keep the old image placements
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

## Create a new LXC

Choose a container family, an unused CTID, address and locally administered
unicast MAC. For example, a pending entry in
[`PLANNED`](../inventories/default/placements.py) might be
`Placement("runner03", "10.10.21.23", 151, kind="lxc", mac="02:00:00:00:01:51", scope="kng01-pve")`.
Check the cluster for ID, name, disk, IP and MAC conflicts, including
pending configurations. Check Registry reservations and the target network
for other address users. Review the family and VLAN before publishing the plan.
For a template acceptance test, use a separate inventory with a container
family that has no service assignments. Keep it outside normal rollout groups.

After updating the controller and publishing the template, run the command
with the planned host name.

```sh
atlas run --timeout 1800 host-ctl create runner03
```

The controller reserves the address, starts an unprivileged guest with
autostart enabled and binds the CTID and MAC in Registry. Compare the live
guest's root volume, address, VLAN and MAC with the plan and the assigned
Registry interface. Keep the exact plan during verification. After an
interruption, inspect the Proxmox task and retry the same command if
ownership matches. A retry can start a stopped LXC. A running LXC should
resume without another allocation or root disk.

### Verify access before provisioning

`READY` confirms that the container is running and registered. The first
boot still needs DNS and outbound package access to install OpenSSH and
Python. Use a trusted guest console to inspect bootstrap and read the host
key fingerprint.

```sh
test -f /var/lib/talos-ssh-ready
systemctl is-active sshd
ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub -E sha256
```

A passwordless bootstrap can leave the default console at a login prompt.
Arrange authenticated console access before handoff. The Proxmox shell
console grants guest shell access to console operators. Restrict it to the
intended guest and approved window. Check both current and pending settings
before connecting and restore the original console mode afterwards.
A pending setting may require a coordinated shutdown and start.

If the marker is absent, inspect `journalctl -u talos-first-boot.service`
before retrying setup. Match the ED25519 fingerprint independently before
recording the key against the inventory IP in the operator's `known_hosts`.
Stop on a mismatch. Check key-only login, guest identity and sudo access.

```sh
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -i ~/.ssh/infra ops@ADDRESS \
  'hostname && cat /etc/fedora-release && python3 --version && sudo -n true'
```

Remove the plan after verification and confirm the same identity appears
in the normal Registry-backed inventory. Prepare service credentials and
monitoring enrollment before running `provision HOST --dry-run`, then
`provision HOST`. Verify the intended services and repeat the dry run.

### Operate a registered LXC

Use the registered host name after removing the construction plan.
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
the registration is complete, remove the plan and retain the original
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
Use the current container name as the source. Select a target cluster with
a VLAN-aware bridge and reserve a distinct CTID and temporary IP. Publish the
shared template and run `host-ctl stage <source>-next`.

The replacement installs OpenSSH and authorizes the operator key for `ops`.
Root login and password authentication are disabled.
Verify the SSH host key independently before connecting. Staging leaves
autostart disabled and the existing container online. The staging allocation
is separate from production Ansible groups, DNS publication and monitoring.
If creation is interrupted, inspect the task, archive and guest before retrying.
Handle service state, identity transfer and cutover separately.

After verifying the new service and withdrawing its predecessor, remove the
staging entry. Update the registered container's CTID, assigned address and MAC,
and select the Fedora container profile for its family. Keep the original
agent PSK for a previously enrolled container.

## VM allocation

Set the VM profile once in the [family recipe](../inventories/default/recipes/).
Select a pending VM's name, address, VMID and cluster scope in
[`PLANNED`](../inventories/default/placements.py). For example,
`Placement("app02", "10.10.21.22", 150, scope="kng01-pve")` would select the `app` recipe.
Check availability first. Only `host-ctl create app02` can use this pending
placement. Remove it after successful registration. A registered machine can
be reconfigured without a plan.

The [provider](../inventories/default/providers.py) selects the
[boot disk settings](https://github.com/alflag-org/talos/blob/master/docs/recipes.md#host-recipes)
by storage ID within its cluster. They apply to the OS drive of managed
VMs. External data disks retain their own options. Before activating a
changed policy, coordinate maintenance for existing guests and verify
their current Proxmox settings after a clean shutdown and start. Pending
changes block Talos operations.

For a planned VM, select the VLAN by its lower-case name in `Placement.zone`
(default `infra`). For a registered host, the assigned IP's prefix selects the
VLAN. The controller resolves the provider's [resolver names](../inventories/default/network.py)
to registered addresses. Keep
the operator's Cloud-Init key at `~/.ssh/infra.pub` stable. Review DNS
publication and cluster membership before applying shared roles.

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
For a Fedora container, record its MAC on that interface. Only names with a numeric suffix and a matching family are selected. Incomplete or ambiguous addresses on managed machines stop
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
The [allocation adapter](../scripts/global_registry.py) reserves its IP before
cloning and binds the verified UUID before configuration. Reconcile imported
assets before enabling VM lifecycle operations. A recipe match alone cannot
authorize removal.

The adapter uses descriptions on its IP, VM and interface records to track
ownership and deletion. Leave them intact. After an interrupted write, inspect
the audit log and the live guest before retrying. A pending deletion can resume
from the detached IP when the VM record has already been removed. A missing
guest without recorded deletion intent requires investigation.

## Define a family recipe

Define one `RECIPE` per [family module](../inventories/default/recipes/).
Drop the trailing digits from the host name and replace hyphens with underscores.
For example, `game-node01` uses [game_node.py](../inventories/default/recipes/game_node.py).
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
applies to managed VMs. Assign traffic bindings in `routes`. The `create`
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

## Build and verify a VM

[Update the controller checkouts](../README.md#set-up-and-update-the-controller)
after changing recipes or inventory definitions. Inspect a registered host with
`inventories/default/hosts.py --host app01`. For a new guest, review its
[planned placement](#vm-allocation) before starting the build.

```sh
host-ctl create app02
```

Actions take effect immediately. Talos prepares a missing template, creates
the guest and invokes the site configuration hook. Keep SSH host key verification
enabled. If trust is missing, verify the key through the console, record it
for the inventory address and repeat the same command. The
[target guard](../playbooks/operations/recipe.yml) verifies host, address,
machine UUID, Fedora release and component assignment before applying roles.
A DNS member must answer the expected SOA query directly. Adding a resolver
leaves the published client list unchanged.

Check a second convergence, enforcing SELinux, updates, service behavior and
recovery before transferring production traffic. Use a standby recipe for
manual acceptance. For a host with traffic bindings, use `host-ctl in HOST` when ready. Ordinary Ansible
convergence never changes service membership.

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
A later `create` requires a new planned placement and creates a fresh VM. Restore application data separately.

## Preinstalled physical machines

Register a device in the cluster scope with source `smbios` and the verified
SMBIOS UUID as source ID. Select the physical machine profile in its recipe. Require the
same operator and verified SSH key. Only `create`, `in` and `out` are available.
Automatic admission requires a routing adapter that can distinguish a new
member from one taken out for maintenance.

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
