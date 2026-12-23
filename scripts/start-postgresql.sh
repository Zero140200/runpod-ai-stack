#!/bin/bash
set -euo pipefail
export PATH="$(pg_config --bindir):$PATH"
if [[ "${POSTGRES_MODE:-local}" == external ]]; then
  echo "External PostgreSQL selected; embedded server disabled."
  exec sleep infinity
fi
root=${POSTGRES_STORAGE_ROOT:-/workspace/postgresql}
data="$root/data"
if [[ "$root" != /workspace/postgresql && -s /workspace/postgresql/data/PG_VERSION && ! -s "$data/PG_VERSION" ]]; then
  echo "Existing PostgreSQL database requires explicit migration before changing storage." >&2
  exit 1
fi
# Keep strict database permissions, but isolate failures to this service.
mkdir -p "$root"
chmod 700 "$root"
chown postgres:postgres "$root"
if [ ! -s "$data/PG_VERSION" ]; then
  runuser -u postgres -- initdb -D "$data" --auth-local=peer --auth-host=scram-sha-256
fi
exec runuser -u postgres -- postgres -D "$data" -h 127.0.0.1 -p 5432 -k /tmp
