# Restore the MCPlayNetwork wiki

Use the [web-mcplay family](../inventories/default/recipes/web_mcplay.py)
for a single writable DokuWiki instance. Follow the
[Fedora allocation procedure](fedora.md#build-a-vm-or-container) before
running `host-ctl create web-mcplay`. Keep the source read-only while taking
the final archive and until the new instance owns writes.

Stage the gzip-compressed tar archive at the
[inventory path](../inventories/default/group_vars/svc_dokuwiki.yml)
under the controller operator's home. Use a private directory and file mode
`0600`. The archive contains user records and notification credentials.
Keep it outside Git. Run `tar -C SITE -czf ARCHIVE .` from outside the wiki
root and review the archive's SHA-256 in inventory before use. Review
the [import tasks](../roles/services/dokuwiki/tasks/restore.yml) when changing
the bundled plugins.

The first import requires an empty retained volume. On interruption, inspect
any staging files before retrying. An existing site keeps its pages, history,
configuration, and installed code on subsequent runs. Back up that volume
independently. Changing the archive does not upgrade a running site.

Administrators can install and update plugins and templates through DokuWiki's
extension manager. These extensions run as PHP code. Keep core files owned by
root and upgrade the core separately after backing up the site.

The archive sets `$http->http = '1.1'` in the bundled extension manager's
`Installer::downloadArchive()` because some GitHub ZIP downloads arrive
truncated over HTTP/1.0. A core upgrade can replace this file. Verify that
PHP-FPM can download and extract a complete archive before switching releases.

Build acceptance uses the wiki hostname against the guest's loopback listener.
Caddy also accepts requests for that hostname from the inventory's tunnel
connectors. Check the restored content and permissions through the connectors
before pointing the public hostname at the tunnel. Verify the public hostname
separately before retiring the source.

Keep TLS termination at Cloudflare and use HTTP to the origin. Caddy serves
static assets and forwards PHP requests to the local PHP-FPM socket. The
`dokuwiki` account runs the PHP workers and owns the writable wiki directories.
Run wiki maintenance commands as that account. Fedora still supplies the
`apache` account as a package dependency.
