#!/bin/bash
set -euo pipefail
export NO_PROXY="${NO_PROXY:+${NO_PROXY},}${no_proxy:+${no_proxy},}localhost,127.0.0.1,::1"
export no_proxy="$NO_PROXY" DISABLE_TELEMETRY=true OLLAMA_NO_CLOUD=1
# The primary WebUI deployment is intentionally vLLM-only. Old template
# engine/fallback values must not activate another engine behind the UI.
export NEMOTRON_ENGINE=vllm DEEPSEEK_ENGINE=vllm ENABLE_OLLAMA_FALLBACK=false
export STACK_DEFAULT_MODEL="${STACK_DEFAULT_MODEL:-nemotron}"
case "$STACK_DEFAULT_MODEL" in nemotron|deepseek) ;; *) echo "STACK_DEFAULT_MODEL must be nemotron or deepseek" >&2; exit 1;; esac
export STACK_ENABLE_QDRANT="${STACK_ENABLE_QDRANT:-false}"
export STACK_ENABLE_POSTGRES="${STACK_ENABLE_POSTGRES:-false}"
export STACK_ENABLE_N8N="${STACK_ENABLE_N8N:-false}"
for flag in STACK_ENABLE_QDRANT STACK_ENABLE_POSTGRES STACK_ENABLE_N8N; do
  [[ "${!flag}" == true || "${!flag}" == false ]] || { echo "$flag must be true or false" >&2; exit 1; }
done
if [[ "$STACK_ENABLE_N8N" == true && "$STACK_ENABLE_POSTGRES" != true && "${POSTGRES_MODE:-local}" != external ]]; then
  echo "n8n needs local PostgreSQL enabled or separately configured external PostgreSQL" >&2; exit 1
fi
mkdir -p "${HF_HOME:-/workspace/huggingface}" "${OLLAMA_MODELS:-/workspace/ollama/models}" /workspace/logs
# Unlike legacy start.sh, never migrate the AnythingLLM storage or saved preferences.
# Fail early on missing bootstrap settings rather than exposing an empty admin screen.
/bin/bash /opt/stack/scripts/start-openwebui.sh --check
exec /usr/bin/supervisord -n -c /etc/supervisor/openwebui.conf
