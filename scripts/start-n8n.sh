#!/bin/bash
set -euo pipefail
export PATH="$(pg_config --bindir):$PATH"
umask 077
if [[ "${POSTGRES_MODE:-local}" == external ]]; then
  : "${DB_POSTGRESDB_HOST:?External PostgreSQL host required}"
  : "${DB_POSTGRESDB_DATABASE:?External PostgreSQL database required}"
  : "${DB_POSTGRESDB_USER:?External PostgreSQL user required}"
  : "${DB_POSTGRESDB_PASSWORD:?External PostgreSQL password required}"
  export DB_TYPE=postgresdb DB_POSTGRESDB_PORT="${DB_POSTGRESDB_PORT:-5432}"
  export DB_POSTGRESDB_SSL_ENABLED="${DB_POSTGRESDB_SSL_ENABLED:-true}"
  export DB_POSTGRESDB_SSL_REJECT_UNAUTHORIZED="${DB_POSTGRESDB_SSL_REJECT_UNAUTHORIZED:-true}"
  export N8N_SECURE_COOKIE=true
  for i in $(seq 1 120); do
    if pg_isready -h "$DB_POSTGRESDB_HOST" -p "$DB_POSTGRESDB_PORT" -U "$DB_POSTGRESDB_USER" -d "$DB_POSTGRESDB_DATABASE" >/dev/null; then break; fi
    sleep 2
  done
  pg_isready -h "$DB_POSTGRESDB_HOST" -p "$DB_POSTGRESDB_PORT" -U "$DB_POSTGRESDB_USER" -d "$DB_POSTGRESDB_DATABASE"
  # pg_isready alone does not validate authentication or TLS.
  if [[ "$DB_POSTGRESDB_SSL_ENABLED" == true ]]; then
    if [[ "$DB_POSTGRESDB_SSL_REJECT_UNAUTHORIZED" == true ]]; then
      export PGSSLMODE=verify-full
      export PGSSLROOTCERT="${PGSSLROOTCERT:-/etc/ssl/certs/ca-certificates.crt}"
    else
      export PGSSLMODE=require
    fi
  else
    export PGSSLMODE=disable
  fi
  PGPASSWORD="$DB_POSTGRESDB_PASSWORD" PGCONNECT_TIMEOUT=10 psql -X -w -h "$DB_POSTGRESDB_HOST" -p "$DB_POSTGRESDB_PORT" -U "$DB_POSTGRESDB_USER" -d "$DB_POSTGRESDB_DATABASE" -v ON_ERROR_STOP=1 -Atc 'SELECT 1' >/dev/null
  exec n8n start
fi
for i in $(seq 1 120); do
  if pg_isready -h /tmp -p 5432 -U postgres >/dev/null; then break; fi
  sleep 2
done
pg_isready -h /tmp -p 5432 -U postgres
secret=/workspace/n8n/.db-password
if [ ! -s "$secret" ]; then
  python3 -c 'import secrets; print(secrets.token_hex(32))' > "$secret"
fi
export DB_POSTGRESDB_PASSWORD="$(cat "$secret")"
[[ "$DB_POSTGRESDB_PASSWORD" =~ ^[a-f0-9]{64}$ ]]
runuser -u postgres -- psql -h /tmp -v ON_ERROR_STOP=1 -c "DO \$\$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='n8n') THEN CREATE ROLE n8n LOGIN; END IF; END \$\$;"
runuser -u postgres -- psql -h /tmp -v ON_ERROR_STOP=1 -c "ALTER ROLE n8n PASSWORD '$DB_POSTGRESDB_PASSWORD';"
if ! runuser -u postgres -- psql -h /tmp -Atc "SELECT 1 FROM pg_database WHERE datname='n8n'" | grep -qx 1; then
  runuser -u postgres -- createdb -h /tmp -O n8n n8n
fi
export DB_TYPE=postgresdb DB_POSTGRESDB_HOST=127.0.0.1 DB_POSTGRESDB_PORT=5432 DB_POSTGRESDB_DATABASE=n8n DB_POSTGRESDB_USER=n8n
PGPASSWORD="$DB_POSTGRESDB_PASSWORD" PGCONNECT_TIMEOUT=10 psql -X -w -h 127.0.0.1 -p 5432 -U n8n -d n8n -v ON_ERROR_STOP=1 -Atc 'SELECT 1' >/dev/null
export N8N_SECURE_COOKIE=true
exec n8n start
