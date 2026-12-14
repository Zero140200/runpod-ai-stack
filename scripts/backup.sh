#!/bin/bash
set -euo pipefail
umask 077
# Run only after stopping AnythingLLM writes (offline volume maintenance).
: "${CONFIRM_OFFLINE:?Set CONFIRM_OFFLINE=yes after stopping application writes}"
[[ "$CONFIRM_OFFLINE" == yes ]]
dest="${1:?Specify backup directory on separate trusted storage}"
mkdir -p "$dest"
file="$dest/anythingllm-$(date -u +%Y%m%dT%H%M%SZ).tar.gz"
tar -C /workspace/anythingllm -czf "$file.tmp" storage
mv "$file.tmp" "$file"
sha256sum "$file" > "$file.sha256"
