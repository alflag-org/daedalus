# GameAP enrollment and recovery

Preparation and enrollment are separate operations. Provisioning a node makes
it ready for registration; it does not establish an authenticated connection
to the Panel. Before enrollment, verify network reachability and the dedicated
data volume through the [service roles](../roles/services/).

## Prepare a new Fedora VM

The [game-node01 recipe](../inventories/recipes/game-node01.yml) is outside
the active inventory. It installs the Daemon in standby without creating game
directories, starting the service or contacting the Panel.

Reserve the address, VMID and VLAN 120 VNet and configure the
[Fedora template placement](fedora.md#image-lifecycle). Resolve the old
guest's name and preserve its data and registration before reusing the name.
At cutover, replace the host variables with the completed recipe. Move the
host from `dmz` to `infra` with its reserved address and remove `os_ubuntu`.
Keep the VM, Proxmox and Daemon assignments. Leave the replacement out of
`svc_zabbix_agent` until its monitoring adapter is ready. Review existing
monitoring separately, as removing membership preserves its history.

Deploy the matching controller releases and use `host-ctl create game-node01`.
Attach the data disk separately and record its exact Proxmox volume ID in
`proxmox_vm.external_scsi1`. Mount the verified volume at `/srv/gameap`
outside the role, remove the installation-only flag, refresh the controller
and run `provision` for this host before enrollment. Talos refuses deletion
while the external volume is declared.

## Enrollment

Use the [enrollment operation](../playbooks/operations/gameap-enroll-daemon.yml)
through the [normal execution workflow](../README.md#run), selecting one node.
Obtain a fresh connect credential from the Panel and enter it at the hidden
prompt. Treat it as a one-time credential; do not save it in inventory or a
secret provider.

After enrollment, confirm that the Panel recognizes the node as online.
Process liveness and local configuration checks alone do not establish a working
authenticated connection. Check mode does not perform enrollment.

## Recovery

A failed enrollment may already have registered the node on the Panel. Inspect
both ends before attempting recovery; an uncertain outcome is not permission
to consume another credential. Preserve issued identity and certificates rather
than deleting them or registering again as a general connection fix.

Preserve existing Panel data and encryption keys during upgrades. Inspect a
partially initialized database instead of recreating it automatically. Service
convergence does not replace backup and restore verification.

Use [inventory](../inventories/) and the service roles for current deployment
values, credential requirements, and validation behavior. Keep diagnostic logs
local and redact credentials before sharing them.
