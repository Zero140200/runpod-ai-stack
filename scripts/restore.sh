#!/bin/bash
set -euo pipefail
umask 077
[[ "${CONFIRM_OFFLINE:-}" == yes ]]
file="${1:?Specify trusted backup archive}"
sha256sum -c "$file.sha256"
[[ ! -e /workspace/anythingllm/storage ]] || { echo "Refusing to overwrite existing storage"; exit 1; }
mkdir -p /workspace/anythingllm
tar --no-same-owner -xzf "$file" -C /workspace/anythingllm
