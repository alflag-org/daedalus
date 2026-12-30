# Central logging

The [Vector role](../roles/vector/) collects the system journal, Atlas run
history and application logs on Linux. Each location has one receiver. The
receiver writes newline-delimited JSON by **UTC receipt hour**. The event
time stays in `timestamp`. A fallback to receipt time sets
`attributes.timestamp_fallback`. To investigate a delayed event, search
the hours in which the receiver was available.
Grant read access through the `central-logs` group. Membership in the
service account's group would also grant access to the transport key.

Look for an Atlas run ID in both the execution record and the operation
record. The latter identifies the registered target of a Daedalus operation.
The execution host stays in `host`. The logger omits command arguments,
environment variables and Ansible child output.

## Choose the log source

Keep Atlas run history and application diagnostics in the Atlas locations.
For middleware, use the journal when it already carries the event. Configure
file inputs for records that the service writes separately. A file reader
needs access to each log after rotation. Never grant directory-wide read
access to the MySQL binary or relay logs.

The [sender](../roles/vector/templates/local.yaml.j2) removes
SQL text, audit command arguments and Caddy request headers from the dedicated
inputs before forwarding. It expects MySQL's standard slow log format and
line-delimited JSON for Caddy. Enable access logging at the web server first,
then reapply Vector after the file exists. On managed Podman units the
container's journal record carries the container identity. The attached
client also echoes the stream, so the agent skips that copy.

The [file sources](../roles/vector/templates/sources.yaml.j2) resume audit
and MySQL slow logs from checkpoints across rename-based rotation. Keep
numbered files uncompressed for the expected outage window. A first run
or a lost checkpoint can replay retained records. Deleted, compressed and
out-of-range rotations cannot be recovered by these inputs.

On Fedora VMs, auditd assigns its log files to a dedicated group. Only the
Vector service receives this supplementary group. The role checks file access
before excluding the corresponding audit stream from the journal source.
Check the kernel's audit loss counter independently of Vector's counters.

## Proxmox journal

Apply the receiver before enabling the controller's journal reader. The
[reader](../roles/vector/files/proxmox_journal.py) uses the controller's
existing Atlas credentials and the provider's verified HTTPS endpoint.
The Vector user and the receiver do not need Proxmox credentials.
The reader resumes after its saved cursor and starts with the latest 100
entries when first installed. The receiver assigns the inventory node name
only to events from the controller's reader unit.

If the reader fails, inspect `journalctl -u vector-proxmox.service` on the
controller and verify API access and journal retention. Preserve the cursor
when recovering the service. Removing it causes a new initial read and
can skip older entries or repeat recent ones.

## Establish trust and storage

Use the [CA operation](../playbooks/operations/vector-ca.yml) once on the
controller with `secret-requirements/none.yml`. Protect and back up its
signing key separately. If the issuer is lost, recover the same CA before
reapplying agents. Each host keeps its own key. Convergence renews certificates
inside the renewal window. Reapply before the expiry alert becomes an outage.

Use the [Fedora workflow](fedora.md) and the
[log recipe](../inventories/default/recipes/log.py) for a new receiver.
Match the retained log filesystem to its Proxmox volume. VMs use the disk
serial and filesystem UUID. For an unprivileged LXC, verify the managed
volume and mount path in Proxmox. Pin its volume ID on `LOG_MOUNT` in
the recipe and record `stat -f -c %i /var/log/central` as the quoted
`vector_filesystem_id` in host variables. Keep the log mount separate
from the OS. A missing or mismatched mount prevents collector startup.
Ordinary convergence never formats a device.

New collectors keep Vector's disk buffer and checkpoints under
`/var/lib/vector` on the OS filesystem. A collector with a separate queue
mount keeps its existing checkpoints. Its queue must be a bind mount of
`/var/lib/vector/buffer` and the service must depend on that mount.
A mismatch stops both convergence and sender changes. Before changing the directory, arrange
a maintenance window, drain pending events, stop Vector and preserve the
complete state including checkpoints and ownership. Verify the destination
filesystem and the new service write permissions before restarting. Do not
discard an existing queue to resolve a failed enrollment.

When transferring a collector with a queue mount to LXC, exclude the
top-level `.vector` directory from the log copy. Transfer that state and
the mounted buffer separately to the OS volume under `/var/lib/vector`.
Verify both trees while the source is stopped and keep it available for
rollback.

Creation enrolls the collector with its own local Zabbix PSK. Preserve that
credential for recovery. If registration is interrupted, inspect the host,
interface and credential identity on the monitoring server before resuming.
Ordinary convergence does not replace the registered credential.

## Roll out and verify

For a single existing machine, use the scoped playbook with the standard
[provision command](../README.md). Check the result before expanding the limit.

```sh
provision playbooks/components/services/vector-agent.yml --limit workbench01 \
  --required-secrets inventories/default/secret-requirements/none.yml --dry-run
```

Omit `--dry-run` to apply. Verify a unique journal message in the receiver's
JSONL, the sender name, both timestamps and its heartbeat. The controller
uses the same playbook or controller setup. The service selectors
`vector-agent` and `vector-aggregator` also apply unnamed assignments.
On hosts with private service logs, the access timer restores traversal
and individual file ACLs after replacement. The MySQL directory also holds
replication data and must never grant inherited read access.

Upgrade existing receivers with `provision --service vector-aggregator`
and then `provision --service collector-monitoring`. Apply the
[Vector checks](../playbooks/operations/zabbix-vector.yml) with
`secret-requirements/zabbix-service-checks.yml` and a limit containing the
receiver and enrolled senders. Do this before changing VM membership so
the receiver has the local probe and its parent items. Repeat the checks
for the same selection when changing archive policy. A partial selection
leaves other senders alone. The monitoring server calls its own API locally.

For a new VM or LXC build, `host-ctl create` refreshes the local receiver,
enables that sender's checks and enrolls the guest's own agent. Acceptance
requires a unique journal event in the guest's JSONL records. A read-only
recheck looks for a recent heartbeat. During `host-ctl delete`, Daedalus
withdraws the mapping and disables the sender's checks before releasing
the IP. Both operations require access to the receiver and monitoring server
and the Zabbix service-check credential. If cleanup fails after guest removal,
restore access and repeat the same delete operation. Leave the reservation
intact. Historical logs and check IDs remain under the original name.

Compare the last receipt with the modification time of the latest nonempty
JSONL file. A stale write time with fresh receipts points to the file sink
or storage. A recent write alone cannot prove every event was persisted.
When archiving is enabled, check the latest archived UTC hour per sender
alongside the oldest pending hour. Later hours can succeed across a gap.

Agents use the [native protocol](https://vector.dev/docs/reference/configuration/sources/vector/)
over mutual TLS. Allow TCP 6000 to the receiver. Keep source addresses
intact. The receiver maps each registered IP to its own listener before
assigning a storage name. Direct access to those listeners is blocked.
Membership refreshes reload the validated configuration and verify the
listener set. Changes to the binary, service unit or keys require a restart.
Syslog accepts only the configured device IPs. Prefer TCP where supported.
Syslog has no end-to-end confirmation. Disk buffers are bounded and an
extended outage can exceed local journal retention.

## Archive and retire

With the archive disabled, local files accumulate until an operator frees
space or enables transfer. Review both remaining space and the projected
time to exhaustion, especially after a change in log volume. Use the
[archive operation](../playbooks/operations/log-archive.yml) with the matching
[secret declaration](../inventories/default/secret-requirements/log-archive.yml)
only after provisioning a dedicated NAS account, pinning its SSH host key
and verifying the destination supports rsync, hard links and checksum checks.
Manage long-term expiration on the NAS. The collector never mounts it.

The first copy of a closed hour keeps its ordinary filename. An appended
hour is archived as a separate complete version. Use the object named in the
local archive record to avoid counting earlier lines twice. A conflict at the
destination requires inspection. The job continues with other hours after
an isolated conflict and reports a failed batch. Shared transport failures
stop the batch. Local retirement checks the recorded content and remote
checksum again.

Before retiring the receiver, redirect or pause senders, drain buffers and
verify the last closed hours and unarchived files against independent copies.
Stop collection, preserve the external disk and verify that its logs can be
read independently. Talos blocks deletion while that disk is declared.
Handle monitoring retirement separately, including the decision to keep its
history.
