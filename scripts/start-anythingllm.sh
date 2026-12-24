#!/bin/bash
set -euo pipefail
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
endpoint="${QDRANT_ENDPOINT:-http://127.0.0.1:6333}"
headers=()
if [[ -n "${QDRANT_API_KEY:-}" ]]; then
  headers=(-H "api-key: $QDRANT_API_KEY")
fi
for ((i=0;i<120;i++)); do
  if curl -fs --max-time 2 "${headers[@]}" "${endpoint%/}/readyz" >/dev/null; then
    exec /bin/bash /usr/local/bin/docker-entrypoint.sh
  fi
  sleep 1
done
echo 'WARNING: Qdrant readiness timeout; starting AnythingLLM UI in degraded mode. Document embedding and retrieval require a healthy Qdrant endpoint. Existing vector configuration is unchanged.' >&2
exec /bin/bash /usr/local/bin/docker-entrypoint.sh
