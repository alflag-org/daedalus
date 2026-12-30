# Private infrastructure monitoring

Daedalus configures a dedicated `monitor02` VM running Zabbix, PostgreSQL,
PHP and nginx. Monitoring is independent of the shared MySQL ReplicaSet.
Inventory selects monitored hosts; removing an assignment retains its Zabbix
definitions and history. Retire resources explicitly after reviewing retention.

## Prepare the VM and access

The [Fedora recipe](../inventories/default/recipes/monitor.py) runs native PostgreSQL
and Agent 2. Separate systemd services run the server, nginx and PHP-FPM from
pinned Podman images. The server uses its own configuration and executable
directly to avoid the image's database initialization path.
Use a separate [recovery VM](#stage-a-fedora-replacement) for a restore.
Only the active server belongs to `svc_zabbix_server`. It inherits agent membership.

The UI and API use HTTP on the inventory IPv4 address, restricted to the
allowed private source networks. Local access does not require a frontend
certificate or private key. External access goes through the operator-managed
Cloudflare Access path; this role does not create or modify that path. HTTP is
unencrypted between the client or connector and the monitoring VM. Verify the
existing access path and upstream network ACL before deployment; leave
StatusFrame unchanged. Agent traffic remains encrypted with per-host TLS PSKs.

## Apply in stages

Review the [host recipe](../README.md#configure-a-service-or-one-member)
and complete initial setup first.
Review the [secret declarations](../inventories/default/secret-requirements/)
and create their logical names in the existing Atlas secret provider. The agent
PSK secret is a JSON object mapping inventory host names to distinct random
hexadecimal PSKs of at least 256 bits. Do not place values in inventory or
command arguments.

For routine convergence of the restored server, use the verified server recipe.
PostgreSQL must already be running with the restored database and owner,
matching schema, local peer access and loopback-only TCP with SCRAM.
The server requires the existing enrolled identity and its protected local
agent key. The recipe never resets that key or the administrator password.

```bash
provision monitor02 --dry-run
provision monitor02
```

Use the API operations separately. API checks require a
running frontend and existing template/group prerequisites; they are not an
installation simulation. Identity bootstrap skips the permissions module and its
dependent user/token setup in check mode because the permissions module does not
support it. Atlas suppresses
Ansible output, so verify actual target state separately from exit status.
The collection's item and trigger modules report planned changes during check
mode even for unchanged objects. Use an unchanged real API reapply to establish
convergence; those preview change flags are not a reliable drift count.

The Ubuntu bootstrap imports its initial schema into an empty database only. Partial unrelated
schemas and release/schema mismatches stop deployment. The initial administrator
password is replaced through a loopback-only API before publishing the private
HTTP frontend.
If initial import succeeds but administrator setup is interrupted, keep the
frontend private and inspect the database; do not recreate it or leave the default
password active to bypass a failed run.

For Registry builds, `host-ctl create` generates a unique PSK on the guest,
registers the agent through the monitoring server's local API and waits for
fresh active and ICMP values. Keep this local PSK for recovery. A missing key
on an enrolled host or conflicting registration requires inspection. Shared
credential synchronization skips these local identities. Retirement disables
the owned registration and clears its interface IP while preserving history.

For agents using centrally supplied PSKs, add the `monitoring` component
in small batches.
Apply the server playbook to refresh its enrolled-source ingress, synchronize the API host definitions,
then apply agents with an explicit limit. Agents use encrypted active checks
and expose no passive listener. The [cleanup operation](../playbooks/operations/resource-cleanup.yml)
preserves resources on explicitly enrolled monitoring hosts. Review monitoring
history and cleanup declarations before retiring a member.

Fedora guests build Agent 2 from the checksum-pinned upstream source on first
enrollment. Allow space for Fedora build tools and the private build directory.
The transient build has no network access. Update the release and checksum
together after reviewing server compatibility. The agent uses the same PSK
and active checks as Ubuntu hosts. Check a fresh value before adding more VMs.

The default Linux template supplies resource, disk and network checks. The
supplement adds Linux pressure metrics. Service selection follows existing
inventory service assignments and can be overridden per host. Only explicitly
enabled services belong in that selection; do not add a Minecraft unit or an
unregistered Runner based on an assumed service name.

The active Linux template's disk utilization and completed-operation rates use
the same kernel-stat sample as the read/write time rates. The
[disk correction operation](../playbooks/operations/zabbix-linux-disks.yml), with
its matching administrator secret declaration and the `monitor02` limit, updates
only the three existing prototypes. It preserves item identities and history.
Earlier utilization values used weighted I/O time, and earlier await values mixed
collection windows; the correction does not rewrite those historical values.

For existing Cloudflare connectors, the
[monitoring-only component](../playbooks/components/services/cloudflared-monitoring.yml)
selects an explicit loopback metrics listener while preserving the installed
binary and credential file. Use the shared `none.yml` declaration and an explicit
connector limit. It activates peers one at a time and requires a connected
ready response before continuing. The
[Cloudflare API operation](../playbooks/operations/zabbix-cloudflare.yml) uses its
matching administrator secret declaration with the `monitor02` limit to collect
readiness and edge connection counts through existing active agents.
[Cloudflare readiness](https://github.com/cloudflare/cloudflared/blob/master/metrics/readiness.go)
measures connectivity to the edge. StatusFrame continues to cover independent
external availability.

## Replace an enrolled Fedora VM

Use the [agent replacement operation](../playbooks/operations/zabbix-replace-agent.yml)
when a Fedora VM takes over an existing Zabbix host name. Stop the previous
agent first. Keep the original Zabbix host and its encrypted registration.
Use `restored-agent` in the replacement VM recipe and verify its
SSH host key. Run from the controller with exactly the replacement and the
active monitoring server in scope.

```bash
provision playbooks/operations/zabbix-replace-agent.yml \
  --limit game-node01,monitor02 \
  --required-secrets inventories/default/secret-requirements/zabbix-replace-agent.yml --dry-run
```

Repeat without `--dry-run` after reviewing the allocation. The operation
checks the running VM UUID, restores the host's unique TLS key from the
monitoring database and updates the existing agent interface by ID. It
retains the host's history and templates. It also reconciles the monitoring
server's ingress from inventory. Verify that the original host receives
fresh active checks and ICMP data. A failed acceptance check can follow
a successful address change. Inspect both endpoints before retrying.
Routine host convergence uses the restored local key.

## Synchronize with a restricted token

Initial API configuration uses the administrator because retention, users,
actions and templates require administrative access. It also prepares the
`api-host-sync` identity and an ungenerated token. Generate that token once
in the private UI and store its value under the declared Atlas provider name.
The identity has access only to the managed host group, selected template groups
and explicitly allowed synchronization methods. It cannot delete hosts or
change users, actions or global settings.

Use the restricted credential for subsequent inventory enrollment:

```bash
provision playbooks/operations/zabbix-sync-hosts.yml \
  --limit monitor02 \
  --required-secrets inventories/default/secret-requirements/zabbix-sync-hosts.yml --dry-run
provision playbooks/operations/zabbix-sync-hosts.yml \
  --limit monitor02 \
  --required-secrets inventories/default/secret-requirements/zabbix-sync-hosts.yml
```

PSKs are write-only in the API. A SHA-256 tag of each high-entropy key records
which key was applied, allowing unchanged runs to avoid rewriting it. Rotating a
PSK requires synchronizing both the API host and the corresponding agent.
Secret macros must use `type: secret` and resolve values through additional
Atlas secret declarations. Change their non-secret description when rotating
the value: the collection cannot compare masked API values. Never copy a raw
SNMP passphrase into an interface field; reference a secret macro there.

## Add service and device measurements

DNS success, timing and record checks run from `monitor02`, independently of
the DNS hosts' agents. Separate triggers distinguish one failed peer from a
complete recursive or authoritative service failure. Complete failure suppresses
the corresponding individual notifications. Recursive peers additionally resolve
an inventory-declared external name, separately from internal record checks.
Cached answers count as successful resolution. Response time can include an
error reply; use the independent success value when evaluating availability.

For DNS counters on already enrolled agents, use the dedicated
[DNS monitoring component](../playbooks/components/services/zabbix-dns.yml) with
an empty `required_secrets` mapping and an explicit DNS host limit. It configures
local control and the existing agent's collector one peer at a time. The
[DNS API operation](../playbooks/operations/zabbix-dns.yml) uses its matching
administrator secret declaration with the `monitor02` limit. No agent reinstall
or PSK transfer is needed. Recursive DNS additionally enables extended cumulative
statistics. The agent gets permission only for `stats_noreset`, not other DNS
administration commands.
Unbound counters cover queries, cache hits/misses, SERVFAIL and NXDOMAIN; NSD
counters cover queries and response codes. NSD has no recursive cache metrics.
The implementation follows the [Unbound counters](https://unbound.docs.nlnetlabs.nl/en/latest/manpages/unbound-control.html)
and [NSD counters](https://nsd.docs.nlnetlabs.nl/en/latest/manpages/nsd-control.html).

Observe existing MySQL Router clients with the
[Router API operation](../playbooks/operations/zabbix-mysql-router.yml), its
administrator secret declaration and the `monitor02` limit. It uses the existing
agents to read service and kernel listening-socket state from inventory-selected
clients. The default policy keeps authenticated SQL collection disabled.

To opt in, provision the client-local Router monitoring credential and set
`mysql_router_zabbix_sql` for that enrolled client. Apply the
[agent operation](../playbooks/components/services/zabbix-mysql-router.yml)
with the `none.yml` declaration before running the Router API operation.
To withdraw collection, disable it in inventory and apply the API operation
first. The active agent receives a single health bit from a fixed read-only
Themis check of the three SQL routes. It has no topology administration
credential or promotion command. Use [mysql-ctl](mysql-platform.md#change-the-primary)
for operator-authorized changes.

For MySQL, enroll both ReplicaSet members as agents, then assign both to
`svc_zabbix_mysql`. Run the dedicated `zabbix-mysql.yml` playbook with that group
as the limit and its secret declaration. It reads live writability and replication
thread states before creating a local monitoring account through the single
writable member. It never promotes a member. The account can inspect global
status and performance schema, but cannot read application table data. The
official active MySQL template uses a local Unix-socket session; the supplemental
query reports runtime read-only flags without treating inventory names as roles.
After both local sessions work, use the [MySQL API operation](../playbooks/operations/zabbix-mysql.yml)
with its matching administrator secret declaration and the `monitor02` limit.
It updates only the two declared members and requires both existing hosts to
match their provider-managed agent PSK tags before any changes. It does not
bootstrap agents or rotate their keys.

Backup status collection is independent of that SQL account. Use the
[backup monitoring component](../playbooks/components/services/zabbix-mysql-backup.yml)
with the shared `none.yml` declaration and a selected MySQL member, followed by the
[backup API operation](../playbooks/operations/zabbix-mysql-backup.yml) with its
administrator declaration and the `monitor02` limit. These operations read
existing records and timer state; they do not run or schedule backups.
Completion and failure timestamps are evaluated across both members because a
normal Primary skip preserves an earlier completion while clearing current
attempt flags. Missing metadata remains an explicit collection failure. A
completion record establishes that the backup program completed its storage and
validation steps; restoration and off-site recovery require separate evidence.

For network monitoring, register a device as a `router` or `switch` in the
provider's Global Registry location. Assign one IPv4 address on the management
VLAN to a device interface. Inventory adds these devices to
`zabbix_network_devices` under `zabbix_remote_targets`. Keep device-specific
monitoring and connection settings in `host_vars`.
The [network playbook](../playbooks/operations/zabbix-network.yml) synchronizes
only the declared network devices using its matching secret declaration and
`monitor02` limit. Device accounts and source restrictions require separate
approval and setup; this operation changes Zabbix only. Before initial Zabbix SNMP
enrollment, verify authenticated high-capacity interface-counter GETs from
`monitor02` for every interface selected by discovery on each SNMP target, then supply
`ZABBIX_NETWORK_HC_VERIFIED=true` in that operation invocation's environment.
This acknowledgement requires separate actual GET evidence; the API operation
does not test SNMP connectivity. It changes only the standard
Generic template's two traffic OIDs to Counter64, retaining its keys for graph
and trigger compatibility, and refuses unrelated template consumers.

The first network operation adopts existing ICMP items and triggers without
clearing their history. It checks alert behavior before unlinking the ICMP
template, aligns trigger names and lets the standard template inherit the same
entities. Interrupted transitions can be resumed; ambiguous or modified alerts
require inspection. Record existing host ICMP threshold overrides in inventory
before adoption; preparation refuses to discard them or alter packaged alert
behavior. Check mode reports this transition and defers enrollment
that depends on its mutation. Full configuration and restricted synchronization
require this preparation before initial SNMP enrollment.
Each target supplies its actual template selection, interfaces, role tag and
macros through inventory. Use the packaged
[Proxmox VE by HTTP template](https://www.zabbix.com/integrations/proxmox)
with a separately verified read-only API token. Before enrolling the token, use
the [Proxmox template operation](../playbooks/operations/zabbix-proxmox.yml) with
its administrator secret declaration and the `monitor02` limit. It prepares
cluster/node, VM/LXC resource and storage measurements in the packaged template
without registering a Proxmox host. Users, hardware, SMART, certificates, updates
and guest-agent queries are excluded at their collectors or discovery rules;
filtering returned objects alone would still perform those API requests.
The template adds items under a Proxmox monitoring host rather than creating
duplicate guest Agent hosts. Backup/task failures and node I/O latency require
separate collection and acceptance.
Bootstrap requires TLS peer and hostname verification on its HTTP items and
nested prototypes. Trust the node's
CA on the monitoring server and use a private endpoint matching its certificate
before transmitting the token. Obtain device identity,
SNMPv3 algorithms, interface data and supported MIBs from each IX2215, AT-x510
and UPS before registering it. The role requires encrypted SNMPv3 and secret
macro references. VRRP, vendor CPU/memory, UPS runtime and Proxmox backup results
must be checked against actual supported items; this repository assigns no
unverified OIDs or device addresses. Declare private application HTTP responses and TCP endpoints in inventory and apply
[zabbix-service-checks.yml](../playbooks/operations/zabbix-service-checks.yml) with
its matching secret declaration and `monitor02` limit. These checks verify the
expected HTTP status and response body, or TCP connection availability, from the
monitoring server. TCP unavailability notifications follow the declared uptime
policy; collection continues for services whose stop notifications are disabled. They complement
StatusFrame's independent external availability checks.

## Alerts and capacity

Monitoring API configuration creates measurements and triggers without requiring
a notification destination. Configure Discord delivery separately with the
[notification playbook](../playbooks/operations/zabbix-notifications.yml) and its
[secret declaration](../inventories/default/secret-requirements/zabbix-notifications.yml)
using the same explicit server target. That operation uses the packaged Discord
media type and a recipient with read-only host access and no frontend access.
The action sends one problem message and one recovery message and pauses during
maintenance. Review the standard templates' initial thresholds against collected
baselines.

Apply the [dashboard playbook](../playbooks/operations/zabbix-dashboard.yml) with
its matching administrator secret declaration and the `monitor02` limit to create
the inventory-managed infrastructure dashboard. Inventory owns its pages and
widgets; applying again replaces manual changes to that dashboard. The host
navigator opens packaged dashboards for individual hosts. Additional service
panels require verified enrollment and measurements first.

Use the packaged Linux and Zabbix health dashboards to examine usage, saturation,
NVPS, item/host counts, queue, cache and poller utilization, and unsupported items.
Unused VMware, IPMI, Java, trap, connector and report metrics and triggers are
disabled in the health template to match the server's disabled features. Database
size and change per collection interval are measured separately. Investigate
enabled unsupported items rather than increasing resources without measurements.

For independent failure detection, select an off-site heartbeat service and
configure it to alert when three consecutive one-minute heartbeats are missing.
Supply its HTTPS POST endpoint through the separate deadman secret declaration,
then apply `zabbix-deadman.yml` explicitly. A heartbeat is sent only while the
local server and PostgreSQL are ready. The external service must deliver alerts
without relying on the monitored site or Zabbix. No provider is selected
implicitly, and existing StatusFrame configuration is untouched.

## Stage a Fedora replacement

Reserve the candidate address and VMID before deploying the reviewed
[family recipe](../inventories/default/recipes/monitor.py). Follow the [Fedora host
workflow](fedora.md) for the recovery guest. Its recipe stages PostgreSQL tools
and the [pinned server and web images](../inventories/default/group_vars/default/zabbix-images.yml)
in root's Podman store. The [official containers](https://www.zabbix.com/documentation/8.0/en/manual/installation/install/containers)
can initialize an empty database. The recovery component never starts them,
initializes a database or requests Zabbix credentials. Keep the active server, frontend
alias and agent destinations unchanged. Review the additional guest's DNS
records and Atlas peer membership before applying either shared configuration.

For an unprivileged container, verify the registered MAC, UID mapping,
Podman storage and ICMP checks with the pinned server image before switching
traffic. Keep the source VM available for rollback. Start the replacement
with production credentials only after stopping the previous server.

### Preserve history

Rehearse with an isolated copy before scheduling downtime. Keep production
credentials, agents and notification destinations inaccessible to the rehearsal.
Match the source PostgreSQL major, encoding, locale and extensions. Require
both Zabbix schema versions to match the selected release. Use a new local
PostgreSQL cluster with peer authentication and no TCP listener. Create an
unprivileged database owner named `zabbix` and an empty UTF-8 database from
`template0` owned by that role. Never import the initial Zabbix schema here.

For the final copy, stop the old server and quiesce frontend and API writes.
Take a full `pg_dump -Fc` of the monitoring database on the source. Stream
it through authenticated SSH with pipeline error handling, or treat a saved
archive as a secret. For saved files, use restricted storage and authenticated
transfer. Compare the SHA-256 digest with the source before restoring. Keep the old VM and its disks intact.
On the isolated target, as the local PostgreSQL administrator, restore only
into the newly created database. Set `verified_archive` to the verified file
path. The following example uses a database named `zabbix`.

```sh
pg_restore --single-transaction --exit-on-error --no-owner --no-privileges \
  --role=zabbix --dbname=zabbix < "$verified_archive"
```

Run the [read-only comparison](../roles/services/zabbix_server/files/recovery-check.sql)
with `psql -XqAt -d zabbix` on the frozen source and the restored copy using
the SQL file as standard input. Require both commands to succeed and their
outputs to match. The queries scan history and trends. Compare representative
historical values as well. On any failure, keep the target offline and inspect
it before retrying with a fresh database. Do not use `--clean` or overwrite a
previous restore. See [pg_restore](https://www.postgresql.org/docs/18/app-pgrestore.html).

Promote only after the previous server is stopped and the final copy is verified.
Configure the restored owner's password
through Atlas and verify the existing administrator login without resetting it.
Validate the private frontend, agent PSKs, source ACLs for monitored devices,
server ingress and notification routing before switching clients. Preserve
Zabbix host and interface IDs using `host.update`. Update the
self-monitoring identity, address, PostgreSQL service item and calculated
expressions referencing the old name. Retain the previous installation
until data and service checks pass. Change the server assignment and
the private DNS alias together.
For enrolled clients that keep their keys, use the [agent endpoint
operation](../playbooks/operations/zabbix-agent-endpoint.yml) with an explicit
client limit and `none.yml`. It follows the single inventory server, excludes
the server itself and validates the existing identity before replacing the
active destination. Use the previous inventory to reverse that change.
Only one server may poll devices or deliver alerts. Confirm fresh samples as
well as retained history. For rollback, isolate the replacement first and
reconcile any new writes before routing clients back to the old VM.

## Rebuild after data loss

The service does not schedule database backups. The Fedora recipe requires
a restored database and cannot initialize an empty replacement. Without a
usable copy, confirm the loss of history and manual settings before using a
separate bootstrap workflow.

## Update a release explicitly

Keep the existing monitoring VM for an in-place upgrade. Before the maintenance
window, restore a consistent PostgreSQL backup into an isolated instance and run
the selected server against that copy. Isolate it from agents, notification
destinations and the production database. Verify both `dbversion` fields against
the [pinned schema](../roles/components/zabbix_repository/defaults/main.yml) and
check that host definitions, manual settings and historical samples survived.

For cutover, stop the Zabbix server and quiesce frontend/API writes. Take a final
backup and retain the matching packages and configuration for rollback. Change
the APT source and pin to the reviewed release, then upgrade the server, frontend,
SQL scripts and local agent with package auto-start suppressed. Start the new
server and allow its database patches to finish. Verify the schema, API, retained
data and arrival of new samples before reopening the frontend and updating the
remaining agents. Restore the matching database, configuration and packages
together if rollback is required. Normal server convergence checks the release
and schema before managing the installation.

See the [Zabbix package upgrade procedure](https://www.zabbix.com/documentation/8.0/en/manual/installation/upgrade/packages/debian_ubuntu)
for the upstream maintenance steps.

## Accept the deployment

Local checks and an API response do not establish host acceptance. Verify the
selected hosts, services, listeners and exact binary/schema versions after apply,
then repeat the same checks. Confirm enabled items collect real values, discovery
has completed and no unsupported enabled item remains. In a maintenance window,
stop and restore an enrolled agent, then one DNS peer, checking problem and recovery
events. Once notifications are configured, verify actual Discord deliveries.
Validate the independent heartbeat's missing-heartbeat alert. Device collection,
notification delivery and failure injection require the real VM, credentials and
network paths; do not infer them from CI or a test fixture.
