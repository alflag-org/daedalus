# Adding Fedora Cloud guests

[Inventory](../inventories/default/) owns addresses, placement and service
assignments. [Talos](https://github.com/alflag-org/talos) creates individual
QEMU guests through the Proxmox API. Provisioning configures the guest over
SSH. Keep Proxmox nodes out of the managed guest group.

## Allocate capacity

Reserve a free VMID and address, including devices that configure their own IP.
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

## Verify the first guest

Deploy the [controller release](../playbooks/operations/deploy-controller.yml)
before using a new checkout. Supply `atlas_provisioning_archive` from
`git archive --format=tar HEAD` and its `atlas_provisioning_archive_sha256`.
Choose a fresh controller program root for each new archive and retain the
previous release until acceptance.

For subsequent allocation changes deploy [Talos](../playbooks/components/talos.yml) with
[no injected secrets](../inventories/default/secret-requirements/none.yml).
Use the reviewed Provisioning checkout and its matching Python dependencies.
Check `atlas run pve-status`. Review `atlas run pve-template fc45`, then issue
the same command with `--apply` once. Repeat with `atlas run pve-vm worker01`
after verifying the template. An uncertain result requires inspection in
Proxmox. Avoid overlapping changes from other controllers.

Confirm Cloud-Init completion, the SSH host key through the console, operator
sudo, routing and DNS. Record the verified key for the inventory address in the
controller's known hosts. Run [foundation](../playbooks/components/foundation.yml)
with an explicit limit to the new VM, first in check mode. Verify the guest
agent, enforcing SELinux, the DNF security timer and a second convergence.
Schedule any required reboots and release upgrades explicitly. Enroll the peer
and [monitoring](zabbix.md) separately. Check firewall policy, service health
and a restore before directing traffic to the new guest.

## Replace a service

Retain the old Ubuntu assignment and data during verification. Move one service
at a time. If acceptance fails, route traffic back to the previous guest and
inspect any writes before resuming. Retire resources only after accepting the
new service and its backups. Removing an allocation never destroys a VM.

New Fedora allocations exclude LXC, MySQL, Router clients and Zabbix Server.
Keep these on their validated platforms until their respective recovery and
upgrade procedures have been tested.
