# GameAP enrollment and recovery

For MCPlayNetwork, Atlas runs operational commands and Talos manages the guest
lifecycle. Daedalus configures the operating system, GameAP and its middleware.
Manage game servers through the GameAP Panel and run them through the enrolled
Daemon. Velocity routes Minecraft players to the backend servers.

Handle world maintenance, backups and proxy configuration separately. Evaluate
the GameAP REST API and plugins before adding a custom management service.

Preparation and enrollment are separate operations. Provisioning a node makes
it ready for registration; it does not establish an authenticated connection
to the Panel. Before enrollment, verify network reachability and the dedicated
data volume through the [service roles](../roles/services/).

## Prepare a new Fedora VM

The [game-node recipe](../inventories/default/recipes/game_node.py) ties the
imported node to its retained game volume. Provisioning verifies the mounted
filesystem before preparing directories. The Daemon stays inactive until
enrollment.

Verify the [Fedora template placement](fedora.md#image-lifecycle) and resolve
any existing guest with the same name before creation. For an enrolled replacement,
follow the [agent replacement procedure](zabbix.md#replace-an-enrolled-fedora-vm)
before convergence.

[Update the controller checkouts](../README.md#set-up-and-update-the-controller)
before preparing the registered guest. Automatic family creation is disabled.
For a new node, attach its own disk and record the volume ID, serial and
filesystem UUID for that guest. Mount the verified volume at `/srv/gameap`
before provisioning. Talos refuses deletion while the external volume is declared.

## Replace an enrolled VM with an unprivileged container

Keep the original VM and data disk intact. Give the container its own storage
and a temporary management address. Keep the Panel, Router, Daemon, Valkey
and game processes stopped on the replacement during staging.

Before the final copy, block new connections, confirm the proxy has no players,
and wait for each world to finish saving and shutting down. Stop Valkey cleanly.
Verify the complete file tree and checksums after the last write. Preserve
the service accounts, file ownership, Router keyring and existing enrollment.
For the Panel, transfer the closed SQLite database with its sidecars,
certificates and configuration. Verify integrity before starting the service.

Pin the managed mount in the [node recipe](../inventories/default/recipes/game_node.py)
and the filesystem ID from `stat -f -c %i /srv/gameap` in host variables.
Check the mount even when the block device name changes. An empty directory
on the OS filesystem must never become a world or Valkey data directory.

Isolate the VM before transferring its name and address. Verify Router routing,
the authenticated Panel connection, Valkey data and all backend servers before
opening the proxy. If the container has accepted writes, reconcile them before
returning to the old VM. Keep the old VM offline throughout reconciliation.

## Enrollment

Use the [enrollment operation](../playbooks/operations/gameap-enroll-daemon.yml)
through the [normal execution workflow](../README.md#run-an-explicit-operation), selecting one node.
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

RedisChat on Hub and Vanilla shares a local [Valkey service](../roles/services/valkey/).
Daedalus generates the local password on first installation. Configure both
plugins through GameAP and keep the password in the protected backup alongside
the retained game volume. Restore the password before converging a replacement
node with existing chat data.

Use [inventory](../inventories/) and the service roles for current deployment
values, credential requirements, and validation behavior. Keep diagnostic logs
local and redact credentials before sharing them.
