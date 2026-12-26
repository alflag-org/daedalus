#!/usr/bin/env bash
# Run on a verified new VM, never as part of ordinary convergence.
set -euo pipefail
serial=$1 expected_size=$2 dest=$3 uuid=$4 mode=$5
records=$(lsblk -bdnpro NAME,SERIAL,SIZE,TYPE)
mapfile -t devices < <(awk -v serial="$serial" -v bytes="$expected_size" '
    $2==serial && $3==bytes && $4=="disk" {print $1}' <<< "$records")
test "${#devices[@]}" -eq 1
dev=${devices[0]}
test -b "$dev"
test "$(lsblk -nrpo NAME "$dev")" = "$dev"
device_id=$(lsblk -ndro MAJ:MIN "$dev")
root_id=$(findmnt -nro MAJ:MIN --target /)
test -n "$device_id"
test -n "$root_id"
test "$device_id" != "$root_id"
test "$(realpath -m "$dest")" = "$dest"
test ! -e "$dest" || test -d "$dest"
if mountpoint -q "$dest"; then
    test "$(findmnt -nro MAJ:MIN --mountpoint "$dest")" = "$device_id"
else
    if test -d "$dest"; then
        contents=$(find "$dest" -mindepth 1 -print -quit)
        test -z "$contents"
    fi
    mounts=$(lsblk -nro MOUNTPOINTS "$dev")
    test -z "$mounts"
fi
awk -v uuid="UUID=$uuid" -v path="$dest" '
    ($2==path && $1!=uuid) || ($1==uuid && $2!=path) {exit 1}' /etc/fstab
if test "$mode" = initialize; then
    if mountpoint -q "$dest"; then exit 1; fi
    signatures=$(wipefs -n --noheadings --output TYPE "$dev")
    test -z "$signatures"
    holders=$(ls -A "/sys/class/block/${dev##*/}/holders")
    test -z "$holders"
    test ! -e "/dev/disk/by-uuid/$uuid"
    mkfs.ext4 -q -U "$uuid" "$dev"
    udevadm settle
fi
test "$(blkid -s UUID -o value "$dev")" = "$uuid"
test "$(blkid -s TYPE -o value "$dev")" = ext4
if test "$mode" != verify; then
    mkdir -p "$dest"
    if ! awk -v path="$dest" '$2==path {found=1} END {exit !found}' /etc/fstab; then
        printf 'UUID=%s %s ext4 nodev,nosuid,noexec,nofail 0 2\n' "$uuid" "$dest" >> /etc/fstab
        systemctl daemon-reload
    fi
    mountpoint -q "$dest" || mount "$dest"
fi
test "$(findmnt -nro MAJ:MIN --mountpoint "$dest")" = "$device_id"
