#!/bin/bash
set -euo pipefail
mkdir -p "$STORAGE_DIR" "$HF_HOME" "$OLLAMA_MODELS" /workspace/logs
# Reject object-backed filesystems for live application state and model caches.
for dir in "$STORAGE_DIR" "$HF_HOME" "$OLLAMA_MODELS"; do
  fs=$(stat -f -c %T "$dir")
  case "$fs" in
    fuse*|FUSE*)
      echo "WARNING: $dir uses $fs; verify POSIX filesystem compatibility before inference." >&2
      ;;
  esac
  probe=$(mktemp "$dir/.stack-probe.XXXXXX")
  if ! chmod 600 "$probe" || ! mv "$probe" "$probe.renamed"; then
    rm -f "$probe" "$probe.renamed"
    echo "ERROR: $dir does not support required chmod/rename operations. Use a POSIX network volume." >&2
    exit 1
  fi
  rm -f "$probe.renamed"
done
if [ ! -f "$STORAGE_DIR/.env" ]; then touch "$STORAGE_DIR/.env"; fi
# The upstream entrypoint expects its configuration at /app/server/.env.
if [ ! -L /app/server/.env ]; then
  if [ -f /app/server/.env ] && [ ! -s "$STORAGE_DIR/.env" ]; then cp /app/server/.env "$STORAGE_DIR/.env"; fi
  ln -sfn "$STORAGE_DIR/.env" /app/server/.env
fi
exec /usr/bin/supervisord -n -c /etc/supervisor/stack.conf
