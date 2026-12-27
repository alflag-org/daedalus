# Operate the MCPlayNetwork wiki

Use the [web-mcplay family](../inventories/default/recipes/web_mcplay.py)
for a single writable DokuWiki instance. The [service role](../roles/services/dokuwiki/tasks/main.yml)
requires an existing site at `/srv/dokuwiki/site` on the retained volume.
Back up and recover the site independently of host configuration.

If the volume is missing, empty or incomplete, the role stops before changing
the host. Verify the mount and recover the site before retrying. For an
unfinished build, [resume the same guest](fedora.md#build-a-vm-or-container)
with `host-ctl create --host HOST`. For an existing guest, run `provision HOST`.

Administrators can install and update plugins and templates through DokuWiki's
extension manager. These extensions run as PHP code. Keep core files owned by
root and upgrade the core separately after backing up the site.

The extension manager uses `$http->http = '1.1'` in
`Installer::downloadArchive()` because some GitHub ZIP downloads arrive
truncated over HTTP/1.0. A core upgrade can replace this file. Verify that
PHP-FPM can download and extract a complete archive before switching releases.

Build acceptance uses the wiki hostname against the guest's loopback listener.
Caddy also accepts requests for that hostname from the inventory's tunnel
connectors. Check the content and permissions through the connectors
before pointing the public hostname at the tunnel. Verify the public hostname
separately before retiring the source.

Keep TLS termination at Cloudflare and use HTTP to the origin. Caddy serves
static assets and forwards PHP requests to the local PHP-FPM socket. The
`dokuwiki` account runs the PHP workers and owns the writable wiki directories.
Run wiki maintenance commands as that account. Fedora still supplies the
`apache` account as a package dependency.
