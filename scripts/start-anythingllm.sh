#!/bin/bash
set -euo pipefail
endpoint="${QDRANT_ENDPOINT:-http://127.0.0.1:6333}"
headers=()
if [[ -n "${QDRANT_API_KEY:-}" ]]; then
  headers=(-H "api-key: $QDRANT_API_KEY")
fi
for ((i=0;i<120;i++)); do
  if curl -fsS --max-time 2 "${headers[@]}" "${endpoint%/}/readyz" >/dev/null; then
    exec /bin/bash /usr/local/bin/docker-entrypoint.sh
  fi
  sleep 1
done
echo 'Qdrant readiness timeout' >&2
exit 1
