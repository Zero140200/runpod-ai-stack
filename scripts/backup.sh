#!/bin/bash
set -euo pipefail
umask 077
: "${CONFIRM_OFFLINE:?Stop all application and database writes first; set CONFIRM_OFFLINE=yes}"
[[ "$CONFIRM_OFFLINE" == yes ]]
dest="${1:?Specify separate trusted backup storage}"
mkdir -p "$dest"
file="$dest/stack-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
paths=()
for p in "${OPEN_WEBUI_DATA_DIR:-/workspace/openwebui/data}" "${STORAGE_DIR:-/workspace/anythingllm/storage}" "${QDRANT__STORAGE__STORAGE_PATH:-/workspace/qdrant/storage}" "${POSTGRES_STORAGE_ROOT:-/workspace/postgresql}" /workspace/n8n; do
  if [[ -d "$p" ]]; then
    case "$(realpath "$dest")/" in "$(realpath "$p")/"*) echo "Backup destination must not be inside source" >&2; exit 1;; esac
    paths+=("${p#/}")
  fi
done
(( ${#paths[@]} > 0 ))
[[ ! -e "$file" && ! -e "$file.tmp" ]]
trap 'rm -f "$file.tmp"' EXIT
tar -C / -czf "$file.tmp" "${paths[@]}"
tar -tzf "$file.tmp" >/dev/null
mv "$file.tmp" "$file"
sha256sum "$file" > "$file.sha256"
sha256sum -c "$file.sha256"
echo "Offline archive verified; restore testing and separate external database backups still required."
