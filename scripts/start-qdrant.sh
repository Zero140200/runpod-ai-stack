#!/bin/bash
set -euo pipefail
case "${QDRANT_MODE:-local}" in
  external)
    case "${QDRANT_ENDPOINT:-}" in https://*) ;; *) echo "External Qdrant requires HTTPS" >&2; exit 1;; esac
    : "${QDRANT_API_KEY:?External Qdrant requires an API key}"
    echo "External Qdrant selected; embedded server disabled."
    exec sleep infinity
    ;;
  local) ;;
  test-ephemeral)
    if [[ "${QDRANT_TEST_EPHEMERAL_ACK:-}" != disposable-only ]]; then
      echo "Disposable Qdrant requires QDRANT_TEST_EPHEMERAL_ACK=disposable-only" >&2; exit 1
    fi
    if [[ -n "$(find /workspace/qdrant/storage -mindepth 1 -maxdepth 1 -print -quit 2>/dev/null || true)" ]]; then
      echo "Existing vector data detected; refusing disposable mode." >&2; exit 1
    fi
    export QDRANT__STORAGE__STORAGE_PATH=/tmp/stack-qdrant-disposable
    echo "WARNING: Disposable Qdrant test mode; vectors will not survive pod replacement. Do not ingest private or production documents." >&2
    ;;
  *) echo "Invalid QDRANT_MODE" >&2; exit 1;;
esac
path=${QDRANT__STORAGE__STORAGE_PATH:?Missing storage path}
mkdir -p "$path"
if [[ "$(realpath "$path")" != "$(realpath -m /workspace/qdrant/storage)" && -d /workspace/qdrant/storage && -n "$(find /workspace/qdrant/storage -mindepth 1 -maxdepth 1 -print -quit)" && -z "$(find "$path" -mindepth 1 -maxdepth 1 -print -quit)" ]]; then
  echo "Existing Qdrant storage requires explicit migration before changing paths." >&2
  exit 1
fi
fs=$(stat -f -c %T "$path")
case "$fs" in nfs*|fuse*|cifs|smb*) echo "Unsupported Qdrant storage filesystem: $fs; configure external Qdrant or compatible persistent block storage" >&2; exit 1;; esac
export QDRANT__STORAGE__STORAGE_PATH="$path"
if [[ -n "${QDRANT_API_KEY:-}" ]]; then
  export QDRANT__SERVICE__API_KEY="$QDRANT_API_KEY"
fi
exec /usr/local/bin/qdrant --config-path /opt/stack/scripts/qdrant.yaml
