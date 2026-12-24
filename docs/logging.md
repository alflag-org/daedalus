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

The [input configuration](../roles/vector/templates/vector.yaml.j2) removes
SQL text, audit command arguments and Caddy request headers from the dedicated
inputs before forwarding. It expects MySQL's standard slow log format and
line-delimited JSON for Caddy. Enable access logging at the web server first,
then reapply Vector after the file exists. On managed Podman units the
container's journal record carries the container identity. The attached
client also echoes the stream, so the agent skips that copy.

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

Use the [VM creation workflow](fedora.md#build-and-verify-a-host) with the
[log recipe](../inventories/default/recipes/log.py). Start with an unassigned
data volume. After the first boot, verify SSH identity and attach a newly
allocated disk as `scsi1` with serial `vector-HOST`. Confirm VM ownership,
size, identity and absence of partitions, signatures, mounts and other users
before creating an ext4 filesystem on the new device. Record its UUID as
`vector_filesystem_uuid` in host variables and its exact Proxmox volume ID
in the recipe. Repeat `host-ctl create HOST`. Convergence never formats
a device. A missing log mount prevents startup.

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
Creation of a new forwarding VM refreshes its receiver's membership. After
a removal, reapply the receiver to remove the old mapping. Historical logs
remain under the original name.

The file source also watches the configured paths for service logs. If a
service creates or replaces a private log after host provisioning, reapply
the agent on that host to grant read access to the new file. The MySQL
error log shares its directory with replication data, so the agent gets
access to the individual file only.

Apply the [Vector checks](../playbooks/operations/zabbix-vector.yml) with
`secret-requirements/zabbix-service-checks.yml` and a limit containing the
receiver and the deployed senders. This registers last-receipt checks only
for that selection. Check fresh active values and confirm recent receipt
from each sender. The monitoring server calls its own API over local HTTP.

Agents use the [native protocol](https://vector.dev/docs/reference/configuration/sources/vector/)
over mutual TLS. Allow TCP 6000 to the receiver. Keep source addresses
intact. The receiver maps each registered IP to its own listener before
assigning a storage name. Direct access to those listeners is blocked.
Syslog accepts only the configured device IPs. Prefer TCP where supported.
Syslog has no end-to-end confirmation. Disk buffers are bounded and an
extended outage can exceed local journal retention.

## Archive and retire

With the archive disabled, local files accumulate until an operator frees
space or enables transfer. Monitor capacity during this interval. Use the
[archive operation](../playbooks/operations/log-archive.yml) with the matching
[secret declaration](../inventories/default/secret-requirements/log-archive.yml)
only after provisioning a dedicated NAS account, pinning its SSH host key
and verifying the destination supports rsync, hard links and checksum checks.
Manage long-term expiration on the NAS. The collector never mounts it.

The first copy of a closed hour keeps its ordinary filename. An appended
hour is archived as a separate complete version. Use the object named in the
local archive record to avoid counting earlier lines twice. A conflict at the
destination requires inspection. Local retirement checks the recorded content
and remote checksum again.

Before retiring the receiver, redirect or pause senders, drain buffers and
verify the last closed hours and unarchived files against independent copies.
Stop collection, preserve the external disk and verify that its logs can be
read independently. Talos blocks deletion while that disk is declared.
Handle monitoring retirement separately, including the decision to keep its
history.
