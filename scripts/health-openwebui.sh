#!/bin/bash
set -euo pipefail
# This is readiness, not a claim of authenticated chat or retrieval success.
curl --noproxy '*' -fsS --max-time 4 "http://127.0.0.1:${OPEN_WEBUI_PORT:-8080}/ready" |
  /usr/bin/python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("status") is True else 1)'
curl --noproxy '*' -fsS --max-time 4 http://127.0.0.1:4000/health |
  /usr/bin/python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("model_ready") is True else 1)'
if [[ "${STACK_ENABLE_QDRANT:-false}" == true ]]; then
  curl -fsS --max-time 4 -H "api-key: ${QDRANT_API_KEY:-}" "${QDRANT_ENDPOINT%/}/collections" >/dev/null
fi
if [[ "${STACK_ENABLE_POSTGRES:-false}" == true && "${POSTGRES_MODE:-local}" == local ]]; then
  pg_isready -h /tmp -p 5432 -U postgres
fi
if [[ "${STACK_ENABLE_N8N:-false}" == true ]]; then
  curl --noproxy '*' -fsS --max-time 4 http://127.0.0.1:5678/healthz/readiness >/dev/null
fi
