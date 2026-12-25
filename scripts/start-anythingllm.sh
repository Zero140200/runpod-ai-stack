#!/bin/bash
set -euo pipefail
# Wait for the gateway HTTP listener, not GPU model loading. Keep UI accessible in degraded mode.
for ((attempt=0;attempt<30;attempt++)); do
  if curl --noproxy "*" -fs --max-time 2 http://127.0.0.1:4000/v1/models >/dev/null; then
    echo "Gateway HTTP listener ready; model readiness is separate."
    break
  fi
  sleep 1
done
if ((attempt==30)); then
  echo "WARNING: Gateway HTTP listener unavailable; chat may fail. Inspect gateway logs." >&2
fi
# Match the persisted backend preference used by start.sh.
backend=$(/usr/bin/python3 - <<'PY'
import os, re
from pathlib import Path
p = Path(os.environ["STORAGE_DIR"]) / ".env"
value = os.getenv("VECTOR_DB", "qdrant")
if p.is_file():
    for line in p.read_text().splitlines():
        m = re.match(r"^\s*(?:export\s+)?VECTOR_DB\s*=\s*([^#]*)", line)
        if m and m.group(1).strip():
            value = m.group(1).strip().strip("\"'")
print(value)
PY
)
if [[ "$backend" != qdrant ]]; then
  exec /bin/bash /usr/local/bin/docker-entrypoint.sh
fi
# Do not wait for a local database that the storage guard will reject.
if [[ "${QDRANT_MODE:-local}" == local ]]; then
  path=${QDRANT__STORAGE__STORAGE_PATH:-/workspace/qdrant/storage}
  if [[ -d "$path" ]]; then
    fs=$(stat -f -c %T "$path")
    case "$fs" in
      nfs*|fuse*|cifs|smb*)
        echo "ERROR: Local Qdrant cannot start on $fs. Set QDRANT_MODE=external with a reachable HTTPS QDRANT_ENDPOINT and API key, or mount supported persistent block storage. Existing data is unchanged." >&2
        if [[ "${STACK_REQUIRE_VECTOR_READY:-true}" == true ]]; then
          echo "Refusing to advertise a working AnythingLLM service while its selected vector backend is unavailable. Set STACK_REQUIRE_VECTOR_READY=false only for UI recovery." >&2
          exit 1
        fi
        exec /bin/bash /usr/local/bin/docker-entrypoint.sh
        ;;
    esac
  fi
fi
endpoint="${QDRANT_ENDPOINT:-http://127.0.0.1:6333}"
headers=()
if [[ -n "${QDRANT_API_KEY:-}" ]]; then
  headers=(-H "api-key: $QDRANT_API_KEY")
fi
for ((i=0;i<120;i++)); do
  if curl -fs --max-time 2 "${headers[@]}" "${endpoint%/}/collections" >/dev/null; then
    exec /bin/bash /usr/local/bin/docker-entrypoint.sh
  fi
  sleep 1
done
echo 'ERROR: Qdrant readiness timeout; verify endpoint, credentials and storage. Existing vector configuration is unchanged.' >&2
if [[ "${STACK_REQUIRE_VECTOR_READY:-true}" == true ]]; then
  exit 1
fi
echo 'Explicit UI recovery mode: starting without vector readiness.' >&2
exec /bin/bash /usr/local/bin/docker-entrypoint.sh
