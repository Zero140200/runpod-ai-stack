#!/bin/bash
set -euo pipefail
case "${QDRANT_MODE:-local}" in external) case "${QDRANT_ENDPOINT:-}" in https://*) exec sleep infinity;; *) echo "External Qdrant requires a private HTTPS endpoint" >&2; exit 1;; esac;; local) ;; *) echo "Invalid QDRANT_MODE" >&2; exit 1;; esac; fs=$(stat -f -c %T "${QDRANT__STORAGE__STORAGE_PATH:?Missing storage path}"); case "$fs" in nfs*|fuse*|cifs|smb*) echo "Unsupported Qdrant storage filesystem: $fs; configure external Qdrant or compatible persistent block storage" >&2; exit 1;; esac; exec /usr/local/bin/qdrant --config-path /opt/stack/scripts/qdrant.yaml
