#!/bin/bash
set -euo pipefail
export DISABLE_TELEMETRY=true
mkdir -p "$STORAGE_DIR" "$HF_HOME" "$OLLAMA_MODELS" /workspace/logs
# Check required filesystem operations independently.
for dir in "$STORAGE_DIR" "$HF_HOME" "$OLLAMA_MODELS"; do
  fs=$(stat -f -c %T "$dir")
  probe=$(mktemp "$dir/.stack-probe.XXXXXX")
  if ! chmod 600 "$probe"; then
    echo "WARNING: $dir ($fs) does not permit chmod; verify volume access controls." >&2
  fi
  if ! printf '%s' stack-probe > "$probe" || ! mv "$probe" "$probe.renamed" || [ "$(cat "$probe.renamed")" != stack-probe ]; then
    rm -f "$probe" "$probe.renamed"
    echo "ERROR: $dir failed write/rename/read checks." >&2
    exit 1
  fi
  rm -f "$probe.renamed"
done
# Exercise SQLite transactions and cross-connection locking on disposable state.
python3 - <<'PY'
import os, sqlite3, tempfile
with tempfile.TemporaryDirectory(prefix=".stack-sqlite-", dir=os.environ["STORAGE_DIR"]) as directory:
    path = os.path.join(directory, "probe.db")
    a = sqlite3.connect(path, timeout=0)
    b = sqlite3.connect(path, timeout=0)
    try:
        a.execute("CREATE TABLE probe (value TEXT)")
        a.commit()
        a.execute("BEGIN IMMEDIATE")
        a.execute("INSERT INTO probe VALUES ('ok')")
        try:
            b.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower():
                raise
        else:
            b.rollback()
            raise RuntimeError("SQLite writer locking failed")
        a.commit()
        if b.execute("SELECT value FROM probe").fetchone() != ("ok",):
            raise RuntimeError("SQLite readback failed")
    finally:
        b.close()
        a.close()
PY
echo "Storage checks passed: STORAGE_DIR=$STORAGE_DIR"
find "$STORAGE_DIR" -maxdepth 2 -name "*.db" -printf "Existing database: %p (%s bytes)\n"
if [ ! -f "$STORAGE_DIR/.env" ]; then touch "$STORAGE_DIR/.env"; fi
# The upstream entrypoint expects its configuration at /app/server/.env.
if [ ! -L /app/server/.env ]; then
  if [ -f /app/server/.env ] && [ ! -s "$STORAGE_DIR/.env" ]; then cp /app/server/.env "$STORAGE_DIR/.env"; fi
  ln -sfn "$STORAGE_DIR/.env" /app/server/.env
fi
exec /usr/bin/supervisord -n -c /etc/supervisor/stack.conf
