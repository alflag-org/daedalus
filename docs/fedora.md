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
only its allocation. A release override keeps the guest pinned when the
default changes.

```yaml
fedora_release: "45"
proxmox_vm: {template: fc45, vmid: 110, cores: 2, memory_mib: 2048, disk_gib: 16, bridge: vnet1}
```

The controller derives the prefix, gateway, DNS and initial operator key.
Review DNS publication and cluster membership before applying shared roles.
Adding inventory alone does not create anything on Proxmox.

## Build and verify a host

Deploy the [controller release](../playbooks/operations/deploy-controller.yml) from the reviewed checkout before using these recipes. For subsequent allocation changes, refresh [Talos](../playbooks/components/talos.yml) with [no injected secrets](../inventories/default/secret-requirements/none.yml). The controller renders the approved allocations and component assignments. Talos has no independent host database.

```sh
atlas run recipe list
atlas run recipe plan providers/status
atlas run recipe plan images/prepare fc45
atlas run recipe run images/prepare fc45
atlas run recipe plan hosts/create worker01
atlas run recipe run hosts/create worker01
```

Verify the SSH host key through the console and record the verified key for the inventory address on the controller. Confirm first boot, routing and operator sudo. Keep the template name, VMID, approved addresses and public key stable. Inspect the provider's task history after an uncertain response.

```sh
atlas run recipe plan hosts/configure worker01
atlas run recipe run hosts/configure worker01
```

`hosts/build` composes creation and configuration. Use it for a new machine only when the controller can already authenticate the host key. Replaying a build never starts a matching stopped VM. Use `hosts/start` explicitly. Select `--provider proxmox` or `--provider physical` when both are configured.

Each configuration step calls `provision --component` via Atlas. The controller selects the playbook and secret declaration. The [target guard](../playbooks/operations/recipe.yml) requires the exact host, address, machine UUID and Fedora release before applying roles. Foundation skips retired-resource cleanup. DNS, application and monitoring components follow explicit assignments. A resolver must return the expected SOA response directly before later steps run. Adding a recursive server leaves the client list in `network_dns_resolver_hosts` unchanged. Adding an agent still requires separate monitoring enrollment.

Verify the second convergence, enforcing SELinux, automatic security updates, SSH, service behavior and recovery before admitting traffic. Schedule reboots and release upgrades separately.

## Preinstalled physical machines

Use `platform_physical` and one network zone for a preinstalled x86_64 Fedora host. Set `physical_uuid` to the verified SMBIOS UUID. Require the same operator and verified SSH key. Do not assign `proxmox_vm`. Talos can configure the host and operate service bindings. Hardware installation, erasure and power control remain outside this provider.

## Service operations

Declare only reviewed service bindings in the target's host variables. Each binding identifies a specific member. For example, an existing Atlas command can operate a queue consumer.

```yaml
talos_services:
  queue:
    type: atlas
    command: queue-routing
```

```sh
atlas run recipe plan service-out worker01 --service queue
atlas run recipe run service-out worker01 --service queue
atlas run recipe run service-in worker01 --service queue
```

Keep routing state under the service provider's control. Ordinary role convergence never calls these commands. Use `talos_services: {}` only for a host verified to have no bindings. Omitting the field blocks shutdown and deletion. Leave `talos_retirement_command` unset until there is an Atlas command enforcing site backup and allocation policy. See the [recipe contract](https://github.com/alflag-org/talos/blob/74c28915c6bd43ca44ceb5b14cd775e01db5e8b4/docs/recipes.md) for the supported adapters, read-only probes and retirement gates.

## Replace a service

Retain the old Ubuntu assignment and data during verification. Move one service
at a time. If acceptance fails, route traffic back to the previous guest and
inspect any writes before resuming. Retire resources only after accepting the
new service and its backups. Removing an allocation never destroys a VM.

New Fedora allocations exclude LXC, MySQL, Router clients and Zabbix Server.
Keep these on their validated platforms until their respective recovery and
upgrade procedures have been tested.
