#!/usr/bin/bash
set -euo pipefail
archive=$1
binary=$2
staged=$(mktemp "${binary}.XXXXXXXX")
trap 'rm -f "$staged"' EXIT

# The transient user can only return the binary through its output descriptor.
systemd-run --unit=zabbix-agent2-build --quiet --pipe --wait --collect --service-type=exec \
    -p DynamicUser=yes -p PrivateNetwork=yes -p PrivateTmp=yes -p ProtectHome=yes \
    -p RuntimeMaxSec=30min /usr/bin/bash -eu -s -- "$archive" "${binary##*-}" <<'BUILD' | cat >"$staged"
exec 3>&1 >&2
export HOME=/tmp GOPROXY=off GOTOOLCHAIN=local GOMAXPROCS=2
export GOFLAGS="-mod=vendor -buildvcs=false"
cd /tmp
python3 -m tarfile --extract "$1" . --filter data
cd "zabbix-${2}"
./configure --enable-agent2 --with-openssl --prefix=/usr/local --sysconfdir=/etc/zabbix
make -j2
src/go/bin/zabbix_agent2 -V | grep -F 'Compiled with OpenSSL'
cat src/go/bin/zabbix_agent2 >&3
BUILD

test -s "$staged"
chmod 0755 "$staged"
mv -T "$staged" "$binary"
