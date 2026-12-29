# Deploy and operate yomiage

Daedalus prepares the yomiage release and environment, then runs it through
the shared `application@yomiage.service` instance. Review the
[app service recipe](../inventories/default/recipes/app.py) and
[release settings](../inventories/default/group_vars/svc_yomiage.yml) together.

## Authorize private release downloads

Run [controller setup](../README.md#set-up-and-update-the-controller) to update
both the Atlas CLI and the Daedalus Python environment before adding the new
mapping. Install a GitHub App with read-only Contents access to
`viasnake/yomiage`. Configure `github.yomiage.release` in the controller's
`/etc/atlas/secrets.yml` using the
[Atlas GitHub App mapping](https://github.com/alflag-org/atlas/blob/master/docs/reference.rst#github-app-installation-tokens).
Check issuance with `atlas secret check github.yomiage.release`.

Both check and apply download the pinned archive on the controller. The
controller verifies its SHA-256 checksum before extraction. The installation
token stays on the controller and is excluded from the application environment.

## Configure the application

The Bot checks the settings API at startup and uses it for server preferences
and announcements. The billing v2 API handles usage and subscriptions.
Give each API its own Cloudflare Access service token and HMAC signing key
with a distinct key ID. Confirm that each API accepts its credentials before
switching releases. Both API URLs must be HTTPS origins without paths.
When both use the same gateway, the URL mappings can reference the same
Bitwarden record. Optional settings belong to the
[role defaults](../roles/services/yomiage/defaults/main.yml).

The Bot requests the `MESSAGE_CONTENT` intent. Enable Message Content Intent on
the application's Bot page in the Discord Developer Portal, following the
[official gateway guidance](https://github.com/discord/discord-api-docs/blob/main/developers/events/gateway.mdx).
Give the Bot access to the test text and voice channels before testing commands.

Store application credentials, API origins and key IDs in the
Bitwarden Secrets Manager project selected
by the controller's existing `/etc/atlas/secrets.yml`. Give its machine account
read access to those records. For each application credential in the
[secret declaration](../inventories/default/secret-requirements/yomiage.yml),
add a direct reference under `mappings`, for example:

```yaml
mappings:
  yomiage.discord.token:
    secret_id: <Bitwarden-secret-UUID>
```

Extend the existing mappings rather than replacing them. Keep `provider`,
`config`, and unrelated mappings intact. The controller's configured credential
file contains the Bitwarden machine-account access token; it is separate from
the Discord token and must remain caller-owned with mode `0600`. Neither the
provider token nor resolved application inputs belong in inventory, Git,
command arguments, or chat.

`atlas secret check` verifies retrieval without displaying values. Missing
mappings, inaccessible records, and empty values stop Daedalus before
Ansible starts.

The [environment template](../roles/services/yomiage/templates/environment.j2)
maps the resolved inputs to yomiage's environment variables. Daedalus writes
a root-readable environment file under `no_log` without diff output. systemd
reads it before switching to the application user; that user does not need
permission to read the file. This is a persistent credential copy on the managed
host. The controller's injection files are instead temporary and removed after
execution. Do not manually edit the managed environment file or copy a repository
`.env` onto the host.

## Check and apply

Use the [normal execution workflow](../README.md#configure-a-service-or-one-member)
with `provision --service app --dry-run`. Review the result before running
`provision --service app`. The recipe prepares the release and then runs the
generic application component to manage the instance.

Inspect `application@yomiage.service` with systemctl and journalctl on the
managed host.

An active process does not by itself establish Discord or TTS acceptance.
Confirm the Bot connects, then use `/billing`, `/join` and `/settings` in a test server,
post a short message, verify audio playback, and use `/leave`. These checks also
exercise both APIs, Google TTS, and the Discord voice connection.

## Rotate credentials

Update the relevant Bitwarden record while retaining its mapping, check retrieval,
and repeat check/apply. A changed environment restarts an existing active instance.
For HMAC rotation, coordinate the API's key ID and secret with the inventory and
provider record so both endpoints agree. Daedalus retains mutable application
state under `/var/lib/yomiage`; removing assignment does not delete it.
