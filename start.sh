#!/bin/bash
set -euo pipefail
export DISABLE_TELEMETRY=true
# Internal service calls must bypass any inherited HTTP proxy.
export NO_PROXY="${NO_PROXY:+${NO_PROXY},}${no_proxy:+${no_proxy},}localhost,127.0.0.1,::1"
export no_proxy="$NO_PROXY"
# Node clients that honor proxy environment variables use the same bypass list.
mkdir -p /workspace/logs 2>/dev/null || true
if touch /workspace/logs/startup.log 2>/dev/null; then
  exec > >(tee -a /workspace/logs/startup.log) 2>&1
fi
trap 'rc=$?; echo "Startup failed at line $LINENO (exit $rc)" >&2' ERR

# Ignore obsolete single-model configuration from older templates.
unset VLLM_MODEL OLLAMA_MODEL FAILBACK_SECONDS
mkdir -p "$STORAGE_DIR" "$HF_HOME" "$OLLAMA_MODELS" /workspace/logs
# External database mode must not depend on an unused local database directory.
dirs=("$STORAGE_DIR" "$HF_HOME" "$OLLAMA_MODELS")
if [[ "${QDRANT_MODE:-local}" == local ]]; then
  mkdir -p "$QDRANT__STORAGE__STORAGE_PATH"
  dirs+=("$QDRANT__STORAGE__STORAGE_PATH")
fi
# Check required filesystem operations independently.
for dir in "${dirs[@]}"; do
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
# Resolve the saved vector backend before running backend-specific checks.
# AnythingLLM's persisted configuration can override the image default.
saved_vector_db=$(python3 - <<'VECTOR_PREF'
import os, re
from pathlib import Path
p = Path(os.environ["STORAGE_DIR"]) / ".env"
value = ""
if p.is_file():
    for line in p.read_text().splitlines():
        m = re.match(r"^\s*(?:export\s+)?VECTOR_DB\s*=\s*([^#]*)", line)
        if m:
            value = m.group(1).strip().strip("\"'")
print(value)
VECTOR_PREF
)
effective_vector_db=${saved_vector_db:-${VECTOR_DB:-qdrant}}
echo "Effective vector backend: $effective_vector_db"
if [ "$effective_vector_db" = lancedb ]; then
# Test the no-replace rename operation used by modern vector-store commits.
# SQLite can pass while the vector store still fails on a FUSE volume.
python3 - <<'STORAGE_PROBE'
import ctypes, os, tempfile
with tempfile.TemporaryDirectory(prefix=".stack-rename-", dir=os.environ["STORAGE_DIR"]) as d:
    src = os.path.join(d, "source")
    dst = os.path.join(d, "destination")
    with open(src, "wb") as f:
        f.write(b"probe")
    try:
        fn = ctypes.CDLL(None, use_errno=True).renameat2
        fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        fn.restype = ctypes.c_int
        if fn(-100, os.fsencode(src), -100, os.fsencode(dst), 1) != 0:
            raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
        print("Storage rename-no-replace probe passed (not a complete LanceDB test).", flush=True)
    except (OSError, AttributeError) as exc:
        print(f"WARNING: Storage rename-no-replace unsupported ({exc}); do not rely on LanceDB until a compatible POSIX volume and document retrieval are verified.", flush=True)
STORAGE_PROBE
else
  echo "LanceDB-specific rename probe skipped; backend=$effective_vector_db. This does not certify database filesystem compatibility."
fi
# Map upstream's conventional storage path to the same persistent directory.
# Never overwrite an existing database or silently merge two storage trees.
canonical=/app/server/storage
target=$(realpath "$STORAGE_DIR")
if [ "$(realpath -m "$canonical")" != "$target" ]; then
  if [ -L "$canonical" ]; then
    echo "ERROR: Existing storage symlink points elsewhere; refusing to replace it." >&2
    exit 1
  fi
  if [ -d "$canonical" ]; then
    if [ -n "$(find "$canonical" -type f \( -name '*.db' -o -name '*.sqlite*' -o -name '*.db-wal' \) -print -quit)" ]; then
      echo "ERROR: Database exists outside persistent storage; preserve and migrate it before startup." >&2
      exit 1
    fi
    # Preserve image-provided directory rather than deleting it.
    mv "$canonical" "$(mktemp -d /app/server/.storage-original.XXXXXX)/storage"
  elif [ -e "$canonical" ]; then
    echo "ERROR: Unexpected canonical storage path." >&2
    exit 1
  fi
  ln -s "$target" "$canonical"
fi
test "$(realpath "$canonical")" = "$target"
echo "Persistent storage mapping: $canonical -> $target"
echo "Storage checks passed: STORAGE_DIR=$STORAGE_DIR"
find "$STORAGE_DIR" -maxdepth 2 -name "*.db" -printf "Existing database: %p (%s bytes)\n"
if [ ! -f "$STORAGE_DIR/.env" ]; then touch "$STORAGE_DIR/.env"; fi
# The upstream entrypoint expects its configuration at /app/server/.env.
if [ ! -L /app/server/.env ]; then
  if [ -f /app/server/.env ] && [ ! -s "$STORAGE_DIR/.env" ]; then cp /app/server/.env "$STORAGE_DIR/.env"; fi
  ln -sfn "$STORAGE_DIR/.env" /app/server/.env
fi
# Repair the retired bootstrap alias only; preserve either valid selection.
if [ "${GENERIC_OPEN_AI_MODEL_PREF:-}" = litigation ]; then
  export GENERIC_OPEN_AI_MODEL_PREF=nemotron
  echo "Migrated obsolete environment model alias to initial selection nemotron; deepseek remains selectable."
fi
python3 - <<'MODEL_PREF_MIGRATION'
import os, re, shutil, tempfile
from pathlib import Path
path = Path(os.environ["STORAGE_DIR"]) / ".env"
original = path.read_bytes()
pattern = rb"(?m)^([ \t]*(?:export[ \t]+)?GENERIC_OPEN_AI_MODEL_PREF[ \t]*=[ \t]*)(?:litigation|\"litigation\"|'litigation')(?=[ \t]*(?:#[^\r\n]*)?\r?$)"
updated = re.sub(pattern, rb"\g<1>nemotron", original)
if updated != original:
    fd, backup = tempfile.mkstemp(prefix=".env.pre-model-migration.", dir=path.parent)
    with os.fdopen(fd, "wb") as f:
        f.write(original)
    fd, temp = tempfile.mkstemp(prefix=".env.model-migration.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(updated)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    print("Migrated obsolete saved global model alias; existing valid model choices unchanged.", flush=True)
MODEL_PREF_MIGRATION
echo "Model aliases: nemotron, deepseek; environment default=${GENERIC_OPEN_AI_MODEL_PREF:-unset} (saved UI settings may override)"
# Optional services must not prevent core startup.
if ! mkdir -p /workspace/n8n /workspace/postgresql; then
  echo "WARNING: optional service directories unavailable" >&2
fi
exec /usr/bin/supervisord -n -c /etc/supervisor/stack.conf
