#!/bin/bash
set -euo pipefail
for ((i=0;i<120;i++)); do
  if curl -fsS --max-time 2 http://127.0.0.1:6333/readyz >/dev/null; then
    exec /bin/bash /usr/local/bin/docker-entrypoint.sh
  fi
  sleep 1
done
echo 'Qdrant readiness timeout' >&2
exit 1
