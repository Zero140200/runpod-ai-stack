FROM qdrant/qdrant:v1.15.5 AS qdrant
FROM mintplexlabs/anythingllm:latest
USER root
COPY --from=qdrant /qdrant/qdrant /usr/local/bin/qdrant
RUN apt-get update && apt-get install -y --no-install-recommends libunwind8 curl ca-certificates python3 python3-venv zstd supervisor ninja-build build-essential python3.12-dev && rm -rf /var/lib/apt/lists/*
RUN ldd /usr/local/bin/qdrant && ! ldd /usr/local/bin/qdrant | grep -q 'not found' && /usr/local/bin/qdrant --version
RUN curl -fsSL https://ollama.com/install.sh | sh
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
ARG VLLM_VERSION=0.35.0
RUN uv venv --python 3.12 /opt/inference && uv pip install --no-cache --python /opt/inference/bin/python "vllm==${VLLM_VERSION}" fastapi uvicorn httpx
RUN /opt/inference/bin/python -c "import sysconfig, pathlib; p = pathlib.Path(sysconfig.get_path('include')) / 'Python.h'; assert p.is_file(), p" && printf '#include <Python.h>\n' | gcc -x c -fsyntax-only -I"$(/opt/inference/bin/python -c 'import sysconfig; print(sysconfig.get_path("include"))')" -
COPY scripts/ /opt/stack/scripts/
RUN chmod +x /opt/stack/scripts/*.sh
COPY start.sh /opt/stack/start.sh
COPY gateway.py prepare_model.py /opt/stack/
COPY supervisord.conf /etc/supervisor/stack.conf
RUN chmod +x /opt/stack/start.sh
ENV VECTOR_DB=qdrant QDRANT_ENDPOINT=http://127.0.0.1:6333 QDRANT__SERVICE__HOST=127.0.0.1 QDRANT__STORAGE__STORAGE_PATH=/workspace/qdrant/storage QDRANT__TELEMETRY_DISABLED=true
ENV ENABLE_OLLAMA_FALLBACK=true OLLAMA_NO_CLOUD=1 DISABLE_TELEMETRY=true STORAGE_DIR=/workspace/anythingllm/storage HF_HOME=/workspace/huggingface OLLAMA_MODELS=/workspace/ollama/models OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 LLM_PROVIDER=generic-openai GENERIC_OPEN_AI_BASE_PATH=http://127.0.0.1:4000/v1 GENERIC_OPEN_AI_MODEL_PREF=nemotron GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT=32768
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s CMD curl -fsS http://127.0.0.1:6333/readyz && curl -fsS http://127.0.0.1:4000/health && curl -fsS http://127.0.0.1:3001/ >/dev/null || exit 1
EXPOSE 3001
ENTRYPOINT ["/opt/stack/start.sh"]
