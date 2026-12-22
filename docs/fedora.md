# Preparing Fedora hosts

[Inventory](../inventories/default/) owns addresses, placement and service
assignments. [Talos](https://github.com/alflag-org/talos) creates individual
QEMU guests and stages unprivileged LXC replacements through the Proxmox API.
Daedalus configures the guest over SSH. Keep Proxmox nodes out of the managed guest group.

## Allocate capacity

For Proxmox, reserve a free VMID and address, including devices that configure their own IP.
Choose a node, import storage, image storage and a bridge or VNet for the zone.
Register one [Proxmox API token](https://github.com/alflag-org/talos#provider-credentials)
per provider in Atlas. Scope permissions to the managed resources and operations.
Pin the release, build and checksum in the [Python inventory](../inventories/default/machines.py).
Verify the [Fedora signature](https://fedoraproject.org/security/) and signed
Cloud checksum before adding a generation. Keep its name and placement stable.

## Image lifecycle

Create a placement using the reviewed image factory and add it to the
provider's `templates` tuple. A new build needs a fresh name and VMID.
Keep older pins while guests reference them.

After deploying the controller, run `image-ctl status` to inspect the declared
placements and consumers. Talos verifies the target cluster, quorum and node
availability during host and image operations.
`image-ctl create fedora-45-1-4` prepares every placement of that generation.
A host build prepares its own placement automatically.

For an upgrade, add a new generation and allocate new hosts against it. Keep
existing hosts on their original pins. After retiring the old hosts, remove
their allocations and refresh the controller. Keep the old image placements
until `image-ctl delete fedora-45-1-4` succeeds. Then remove the unused pins.
See the [image contract](https://github.com/alflag-org/talos/blob/master/docs/recipes.md#image-recipes)
for access requirements and recovery.

## Stage an LXC replacement

Add one `LXCReplacement` to `STAGING` in the [inventory](../inventories/default/recipes/__init__.py).
Use the current container name as the source and reserve a distinct CTID and
temporary IP. Verify the signed SHA256SUMS for the [Linux Containers image](https://images.linuxcontainers.org/).
Use `python -m scripts.fedora_lxc rootfs.tar.xz fedora-ssh.tar.gz` to prepare the
archive with a first-boot SSH service. Pin its SHA-256 in the allocation and
verify the copy at the corresponding controller path. Keep the original pin
for an existing staging container. Run `host-ctl stage <source>-next` after
deploying the controller.

The replacement installs OpenSSH and authorizes the operator key for `ops`.
Root login and password authentication are disabled.
Verify the SSH host key independently before connecting. Staging leaves
autostart disabled and the existing container online. The staging allocation
is separate from production Ansible groups, DNS publication and monitoring.
If creation is interrupted, inspect the task, archive and guest before retrying.
Handle service state, identity transfer and cutover separately.

After verifying the new service and withdrawing its predecessor, remove the
staging entry and replace the `Ubuntu` declaration in its recipe file with
`FedoraLXC`. Keep the address and service assignments. Record the Proxmox CTID,
release and MAC from the verified container. Use `restored-agent` for a previously
enrolled container. Manual convergence checks its interface, hostname
and unprivileged UID mapping. A monitored container requires its original
agent PSK before convergence.

## VM allocation

Declare a `Guest` in the [recipe file](../inventories/default/recipes/) named
after the hostname prefix. Include new files in the [inventory](../inventories/default/recipes/__init__.py).
The [GameAP allocation](../inventories/default/recipes/game.py) shows the inputs.
Set `tagged=True` on a VLAN-aware bridge to use the zone's VLAN ID.
Leave it unset for an untagged interface or a VNet.
Select a reserved IPv4 address from one [network zone](../inventories/default/network.py).
The controller derives its prefix, gateway, production resolvers and the
operator's Cloud-Init key from `~/.ssh/infra.pub`. Keep this key stable.
Review DNS publication and cluster membership before applying shared roles.
Only explicit server allocations grant lifecycle authority.

## Define the host recipe

List the [components](../inventories/default/components.py) in execution order,
starting with `foundation`. A host run follows this list. Use `operation_groups`
for additional playbook targets such as shared MySQL. The recipe's `services`
field supplies Talos traffic bindings. Leave it empty for a standalone machine.

For a DNS member the selected component determines the SOA probe mode.
Set `probe_zone` when the default zone does not apply. New Zabbix enrollment
requires a monitoring adapter. For a replacement VM with an existing agent
identity, restore the original PSK before convergence and use `restored-agent`
on a standby guest. See the
[Talos adapter contract](https://github.com/alflag-org/talos/blob/master/docs/recipes.md)
for evidence and recovery rules. A VM needs a lifecycle adapter for deletion.

## Build and verify a host

Deploy the [controller release](../playbooks/operations/deploy-controller.yml)
from the reviewed checkout after inventory or recipe changes. The controller
validates the allocations and command registrations without changing guests.

```sh
host-ctl create worker01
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
manual acceptance. Use `host-ctl in worker01` when ready. Ordinary Ansible
convergence never changes service membership.

## Reapply configuration

```sh
provision worker01 --dry-run
provision worker01
```

The host command and manual convergence share one lock and the same
configuration function. For a VM, manual convergence uses the provider token
to verify a running guest and read its SMBIOS UUID. Physical machines use
the reserved UUID. Each component checks the UUID on the SSH target.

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

`host-ctl delete worker01` withdraws services, stops the VM, verifies a backup,
removes the guest, unregisters monitoring and releases the allocation. It
requires the independent allocation record to match the live VM identity.
The recipe stays in Git. A later `create` needs the reservation to be available
and creates a fresh VM. Restore application data separately.

## Preinstalled physical machines

Declare a `Physical` server with one network zone, the verified SMBIOS UUID
and installed Fedora release. Omit the VM lifecycle command. Require the
same operator and verified SSH key. Only `create`, `in` and `out` are available.
Automatic admission requires a routing adapter that can distinguish a new
member from one taken out for maintenance.

## Replace a service

Retain the old Ubuntu assignment and data during verification. Move one service
at a time. If acceptance fails, route traffic back to the previous guest and
inspect any writes before resuming. Retire resources only after accepting the
new service and its backups. Removing an allocation never destroys a VM.

Deploy the controller from a separate operator host with the
[controller playbook](../playbooks/operations/deploy-controller.yml). Its VM
allocation reserves the address, VMID and image in the inventory. The controller
is excluded from `host-ctl` to prevent it from powering itself off. The Fedora
host playbook also excludes the controller from routine host runs.

Use the [database operations](mysql-platform.md) for MySQL and Router clients.

The [Zabbix recovery recipe](zabbix.md#stage-a-fedora-replacement) prepares a
standby VM. The active server recipe requires a verified restored database and
the existing agent identity before starting services.
