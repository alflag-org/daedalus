#!/usr/bin/bash
set -euo pipefail

# Proxmox mounts the whole filesystem. Loop device numbers may change on boot.
path=/var/log/central
[[ $1 =~ ^[0-9a-f]{1,16}$ && ! $1 =~ ^0+$ ]]
test "$(realpath -e "$path")" = "$path"
test "$(findmnt -nro TARGET,FSROOT,FSTYPE --target "$path" --options rw)" = "$path / ext4"
os_device="$(stat -c %d /)"
log_device="$(stat -c %d "$path")"
test "$os_device" != "$log_device"
test "$(stat -f -c %i "$path")" = "$1"
