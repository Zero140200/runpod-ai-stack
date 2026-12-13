#!/bin/bash
set -euo pipefail
mkdir -p "$STORAGE_DIR" "$HF_HOME" "$OLLAMA_MODELS" /workspace/logs
if [ ! -f "$STORAGE_DIR/.env" ]; then touch "$STORAGE_DIR/.env"; fi
# The upstream entrypoint expects its configuration at /app/server/.env.
if [ ! -L /app/server/.env ]; then
  if [ -f /app/server/.env ] && [ ! -s "$STORAGE_DIR/.env" ]; then cp /app/server/.env "$STORAGE_DIR/.env"; fi
  ln -sfn "$STORAGE_DIR/.env" /app/server/.env
fi
exec /usr/bin/supervisord -n -c /etc/supervisor/stack.conf
