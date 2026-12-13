# Preparing Fedora hosts

[Inventory](../inventories/default/) owns addresses, placement and service
assignments. [Talos](https://github.com/alflag-org/talos) creates individual
QEMU guests through the Proxmox API. Provisioning configures the guest over
SSH. Keep Proxmox nodes out of the managed guest group.

## Allocate capacity

For Proxmox, reserve a free VMID and address, including devices that configure their own IP.
Choose a node, import storage, image storage and a bridge or VNet for the zone.
Use distinct Atlas credentials for audit, image import and guest creation.
The [controller](../inventories/default/host_vars/control01.yml) pins reviewed
Fedora images. Verify [Fedora signatures](https://fedoraproject.org/security/)
and the signed Cloud checksum before adding a release. Give each new image a
fresh template name and VMID. Keep older pins while guests reference them.

For example, declare a template on the controller, replacing the sample
identifiers with reviewed allocations.

```yaml
proxmox_templates:
  fc45: {release: 45, node: node1, storage: fast, import_storage: local, vmid: 9000}
```

Add the guest to one network group with its reserved `ansible_host`, plus
`platform_vm` and `provider_proxmox`. In that guest's host variables, declare
its allocation and recipe. A release override keeps the guest pinned when the
default changes.

```yaml
fedora_release: "45"
proxmox_vm: {template: fc45, vmid: 110, cores: 2, memory_mib: 2048, disk_gib: 16, bridge: vnet1}
talos_recipe:
  services: {}
```

The controller derives the prefix, gateway, DNS and initial operator key.
Review DNS publication and cluster membership before applying shared roles.
Adding inventory alone does not create anything on Proxmox.

## Define the host recipe

Every new VM or physical allocation needs a `talos_recipe`. Use `services: {}`
only for a machine with no service bindings. The default initial state is
`standby`. For a host that should start serving after configuration, select
`serving` and declare the complete set of members.

```yaml
talos_recipe:
  on_create: serving
  services:
    queue:
      type: atlas
      command: queue-routing
  monitoring: host-monitor
  lifecycle: host-allocation
```

These names refer to site-installed Atlas commands. See the
[recipe contract](https://github.com/alflag-org/talos/blob/ce6100b0445bd45ca3a1889fc24e3865ae60e1e9/docs/recipes.md)
for adapter inputs, evidence and recovery rules. The controller derives
Provisioning components from service assignments. A Zabbix agent assignment
also needs a monitoring command for enrollment and health checks. The optional
VM lifecycle command owns reservation and backup policy. Deletion is disabled
without it.

## Build and verify a host

Deploy the [controller release](../playbooks/operations/deploy-controller.yml)
from the reviewed checkout. After allocation changes, refresh
[Talos](../playbooks/components/talos.yml) with
[no injected secrets](../inventories/default/secret-requirements/none.yml).
The controller renders the recipe and discovers the Atlas shims. It never
runs a host action during deployment.

```sh
host-ctl create worker01
```

Actions take effect immediately. Talos prepares a missing template, creates
the guest and calls `provision` through Atlas. Keep SSH host key verification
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

Use `platform_physical` and one network zone for a preinstalled x86_64 Fedora
host. Set `physical_uuid` to the verified SMBIOS UUID and declare the recipe
without a VM lifecycle command. Require the same operator and verified SSH
key. Do not assign `proxmox_vm`. Only `create`, `in` and `out` are available.
Automatic admission requires a routing adapter that can distinguish a new
member from one taken out for maintenance.

## Replace a service

Retain the old Ubuntu assignment and data during verification. Move one service
at a time. If acceptance fails, route traffic back to the previous guest and
inspect any writes before resuming. Retire resources only after accepting the
new service and its backups. Removing an allocation never destroys a VM.

New Fedora allocations exclude LXC, MySQL, Router clients and Zabbix Server.
Keep these on their validated platforms until their respective recovery and
upgrade procedures have been tested.
