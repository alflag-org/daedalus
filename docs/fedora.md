# Preparing Fedora hosts

Global Registry supplies registered machines, interfaces and addresses. The
[recipe for each family](../inventories/default/recipes/) supplies construction
settings and ordered assignments. [Talos](https://github.com/alflag-org/talos) creates individual
QEMU guests and stages unprivileged LXC replacements through the Proxmox API.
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

Create a placement using the reviewed image factory and add it to the
provider's `templates` tuple. A family can use the same image name on several
clusters. Give that generation a local node, storage and VMID on each cluster.
A new build needs a fresh name and VMID.
Keep older pins while guests reference them.

After controller setup, run `image-ctl status` to inspect the declared
placements and consumers. Talos verifies the target cluster, quorum and node
availability during host and image operations.
`image-ctl create fedora-45-1-4` prepares every placement of that generation.
A host build prepares its own placement automatically.

For an upgrade, add a new generation and allocate new hosts against it. Keep
existing hosts on their original pins. After retiring the old hosts, remove
their plans, confirm Registry membership and update the controller checkout. Keep the old image placements
until `image-ctl delete fedora-45-1-4` succeeds. Then remove the unused pins.
See the [image contract](https://github.com/alflag-org/talos/blob/master/docs/recipes.md#image-recipes)
for access requirements and recovery.

## Stage an LXC replacement

Add one `LXCReplacement` to `STAGING` in [placements](../inventories/default/placements.py).
Use the current container name as the source. Select a target cluster with
a VLAN-aware bridge and reserve a distinct CTID and temporary IP. Verify the signed SHA256SUMS for the [Linux Containers image](https://images.linuxcontainers.org/).
Use `python -m scripts.fedora_lxc rootfs.tar.xz fedora-ssh.tar.gz` to prepare the
archive with a first-boot SSH service. Pin its SHA-256 in the allocation and
verify the copy at the corresponding controller path. Keep the original pin
for an existing staging container. Run `host-ctl stage <source>-next` after
updating the Daedalus checkout on the controller.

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
is common to all families. Assign traffic bindings in `routes`. The `create`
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

## Build and verify a host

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
between members. A Talos `create` configures the selected machine and
refreshes the receiver's list of registered senders for a new Vector agent.
All three paths use the same lock and configuration function. For a VM,
manual convergence uses the provider token to verify a running guest and
read its SMBIOS UUID. Physical machines use the reserved UUID. Each Ansible
invocation checks the target identity before applying the selected steps.

Manual convergence leaves power, allocation, enrollment and traffic unchanged.
It can restart managed services. Withdraw traffic with `host-ctl out` first
when the change requires maintenance.

## Maintenance and removal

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
