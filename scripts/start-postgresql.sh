#!/bin/bash
set -euo pipefail
export PATH="$(pg_config --bindir):$PATH"
case "${POSTGRES_MODE:-local}" in local|external) ;; *) echo "Invalid POSTGRES_MODE" >&2; exit 1;; esac
if [[ "${POSTGRES_MODE:-local}" == external ]]; then
  echo "External PostgreSQL selected; embedded server disabled."
  exec sleep infinity
fi
root=${POSTGRES_STORAGE_ROOT:-/workspace/postgresql}
data="$root/data"
if [[ "$(realpath -m "$root")" != "$(realpath -m /workspace/postgresql)" && -d /workspace/postgresql/data && -n "$(find /workspace/postgresql/data -mindepth 1 -maxdepth 1 -print -quit)" && ! -s "$data/PG_VERSION" ]]; then
  echo "Existing PostgreSQL database requires explicit migration before changing storage." >&2
  exit 1
fi
# Keep strict database permissions, but isolate failures to this service.
mkdir -p "$root"
# Reject known incompatible network filesystems before attempting ownership changes.
fs=$(stat -f -c %T "$root")
case "$fs" in
  nfs*)
    if [[ "${POSTGRES_ALLOW_NFS:-false}" != true ]] || ! findmnt -n -o OPTIONS -T "$root" | grep -Eq "(^|,)hard(,|$)"; then
      echo "PostgreSQL NFS requires a verified hard mount and explicit POSTGRES_ALLOW_NFS=true after verifying server-side durable sync exports." >&2; exit 1
    fi
    echo "WARNING: PostgreSQL NFS explicitly enabled; operator must verify durable server-side sync exports." >&2;;
  fuse*|cifs|smb*) echo "PostgreSQL requires compatible persistent block storage or POSTGRES_MODE=external (found $fs)." >&2; exit 1;; esac
if ! { [[ "$(stat -c %u "$root")" = "$(id -u postgres)" ]] || chown postgres:postgres "$root"; } || ! { [[ "$(stat -c %a "$root")" = 700 ]] || chmod 700 "$root"; } || ! runuser -u postgres -- test -w "$root"; then
  echo "PostgreSQL storage does not support required ownership or permissions. Configure persistent compatible POSTGRES_STORAGE_ROOT or POSTGRES_MODE=external." >&2
  exit 1
fi
if [[ -d "$data" && ! -s "$data/PG_VERSION" && -n "$(find "$data" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
  echo "Refusing to initialize over nonempty PostgreSQL data directory." >&2
  exit 1
fi
if [ ! -s "$data/PG_VERSION" ]; then
  runuser -u postgres -- initdb -D "$data" --auth-local=peer --auth-host=scram-sha-256
fi
exec runuser -u postgres -- postgres -D "$data" -h 127.0.0.1 -p 5432 -k /tmp
