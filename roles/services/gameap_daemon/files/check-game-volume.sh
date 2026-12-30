#!/usr/bin/bash
set -euo pipefail

# The guest sees the filesystem mounted by Proxmox, not a stable block device.
path=/srv/gameap
[[ $1 =~ ^[0-9a-f]{1,16}$ && ! $1 =~ ^0+$ ]]
test "$(realpath -e "$path")" = "$path"
test "$(findmnt -nro TARGET,FSROOT,FSTYPE --target "$path" --options rw)" = "$path / ext4"
test "$(stat -f -c %i "$path")" = "$1"
volume="$(stat -c %d "$path")"
test "$volume" != "$(stat -c %d /)"
for dir in "$path/servers" "$path/valkey"; do
    test -d "$dir"
    test "$(realpath -e "$dir")" = "$dir"
    test "$(stat -c %d "$dir")" = "$volume"
done
