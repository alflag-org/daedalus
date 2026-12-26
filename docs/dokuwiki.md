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

Build acceptance uses the wiki hostname against the guest's loopback listener.
Keep external traffic off the guest until the content and permissions have
been checked. Publishing requires an explicit listener change, an origin
reachable from the public tunnel, and a DNS record for that tunnel. Verify the
public hostname separately before retiring the source.
