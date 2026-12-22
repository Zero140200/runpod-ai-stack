#!/bin/bash
set -euo pipefail
export PATH="$(pg_config --bindir):$PATH"
data=/workspace/postgresql/data
if [ ! -s "$data/PG_VERSION" ]; then
  runuser -u postgres -- initdb -D "$data" --auth-local=peer --auth-host=scram-sha-256
fi
exec runuser -u postgres -- postgres -D "$data" -h 127.0.0.1 -p 5432 -k /tmp
