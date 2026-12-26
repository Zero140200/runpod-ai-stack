#!/bin/bash
set -euo pipefail
umask 077
export DATA_DIR="${OPEN_WEBUI_DATA_DIR:-/workspace/openwebui/data}"
# Explicit storage boundaries; never reuse or change AnythingLLM's data tree.
legacy=$(realpath -m "${STORAGE_DIR:-/workspace/anythingllm/storage}")
webui=$(realpath -m "$DATA_DIR")
case "$webui/" in "$legacy/"*) echo "Open WebUI data must be separate from AnythingLLM" >&2; exit 1;; esac
case "$legacy/" in "$webui/"*) echo "Open WebUI data cannot contain AnythingLLM storage" >&2; exit 1;; esac
export DATA_DIR="$webui"
: "${WEBUI_SECRET_KEY:?Supply a stable private WEBUI_SECRET_KEY}"
[[ ${#WEBUI_SECRET_KEY} -ge 32 ]] || { echo "Supply a stable private WEBUI_SECRET_KEY (at least 32 characters)" >&2; exit 1; }

# Keep the shared inference gateway as the only model route; do not start
# Ollama independently or inherit unrelated provider settings.
export ENV=prod WEBUI_AUTH=true ENABLE_SIGNUP=false ENABLE_PERSISTENT_CONFIG=false RESET_CONFIG_ON_START=false
export ENABLE_OPENAI_API=true OPENAI_API_BASE_URL=http://127.0.0.1:4000/v1 OPENAI_API_BASE_URLS=http://127.0.0.1:4000/v1
export OPENAI_API_KEY=local-gateway OPENAI_API_KEYS=local-gateway OPENAI_API_CONFIGS='{}'
export ENABLE_OLLAMA_API=false ENABLE_RUNTIMES=false ENABLE_WEB_SEARCH=false ENABLE_CODE_EXECUTION=false ENABLE_CODE_INTERPRETER=false
export ENABLE_PLUGINS=false ENABLE_TOOLS=false ENABLE_FUNCTIONS=false
export TOOL_SERVER_CONNECTIONS='[]' ENABLE_TITLE_GENERATION=false ENABLE_TAGS_GENERATION=false ENABLE_FOLLOW_UP_GENERATION=false
export ENABLE_AUTOCOMPLETE_GENERATION=false ENABLE_SEARCH_QUERY_GENERATION=false
export WEBUI_AUTH_COOKIE_SECURE=true OFFLINE_MODE=true ENABLE_VERSION_UPDATE_CHECK=false SCARF_NO_ANALYTICS=true DO_NOT_TRACK=true ANONYMIZED_TELEMETRY=false
export CUDA_VISIBLE_DEVICES="" HF_HOME=/opt/openwebui-models SENTENCE_TRANSFORMERS_HOME=/opt/openwebui-models TIKTOKEN_CACHE_DIR=/opt/openwebui-models/tiktoken
export EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2 AUXILIARY_EMBEDDING_MODEL=TaylorAI/bge-micro-v2 EMBEDDING_MODEL_TRUST_REMOTE_CODE=false
export EMBEDDING_MODEL_AUTO_UPDATE=false RAG_EMBEDDING_ENGINE="" UVICORN_WORKERS=1
# Default is an independent local SQLite app + Chroma index. Neither is declared
# durable on a network volume without restart and retrieval validation.
unset DATABASE_URL DATABASE_MIGRATION_URL DATABASE_TYPE
if [[ -n "${OPEN_WEBUI_DATABASE_URL:-}" ]]; then
  case "$OPEN_WEBUI_DATABASE_URL" in postgresql://*sslmode=verify-full*|postgresql+psycopg://*sslmode=verify-full*) ;; *) echo "External WebUI PostgreSQL requires a verified TLS URL (sslmode=verify-full)" >&2; exit 1;; esac
  export DATABASE_URL="$OPEN_WEBUI_DATABASE_URL"
fi
export VECTOR_DB="${OPEN_WEBUI_VECTOR_DB:-chroma}"
case "$VECTOR_DB" in
  chroma) unset QDRANT_URI QDRANT_API_KEY;;
  qdrant)
    case "${OPEN_WEBUI_QDRANT_URI:-}" in https://*) ;; *) echo "Open WebUI requires a dedicated HTTPS Qdrant endpoint" >&2; exit 1;; esac
    : "${OPEN_WEBUI_QDRANT_API_KEY:?Supply a dedicated private Qdrant API key}"
    export QDRANT_URI="$OPEN_WEBUI_QDRANT_URI" QDRANT_API_KEY="$OPEN_WEBUI_QDRANT_API_KEY" QDRANT_COLLECTION_PREFIX=open-webui
    ;;
  *) echo "Unsupported OPEN_WEBUI_VECTOR_DB; select chroma or qdrant" >&2; exit 1;;
esac
/usr/bin/python3 /opt/stack/scripts/openwebui-preflight.py
# Shell/Python preflight can be checked without starting any process.
if [[ "${1:-}" == --check ]]; then exit 0; fi
exec /opt/openwebui/bin/open-webui serve --host "${OPEN_WEBUI_BIND:-0.0.0.0}" --port "${OPEN_WEBUI_PORT:-8080}"
