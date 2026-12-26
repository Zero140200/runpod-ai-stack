FROM qdrant/qdrant:v1.18.0@sha256:b3063c673f3973877c038eeecc392bad5011f072ee7892b56c9a8e204a3bdea9 AS qdrant
FROM mintplexlabs/anythingllm:latest@sha256:4dab68427a7db7dfeeb1b28a7dab289210a637093187b8040f1d63dc1f65ecdb AS legacy
USER root
COPY --from=qdrant /qdrant/qdrant /usr/local/bin/qdrant
RUN apt-get update && apt-get install -y --no-install-recommends libunwind8 postgresql curl ca-certificates python3 python3-venv zstd supervisor util-linux ninja-build build-essential python3.12-dev && rm -rf /var/lib/apt/lists/*
RUN ldd /usr/local/bin/qdrant && ! ldd /usr/local/bin/qdrant | grep -q 'not found' && /usr/local/bin/qdrant --version
RUN curl -fsSL https://ollama.com/install.sh | sh
RUN curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin sh
ARG VLLM_VERSION=0.35.0
RUN uv venv --python 3.12 /opt/inference && uv pip install --no-cache --python /opt/inference/bin/python "vllm==${VLLM_VERSION}" fastapi uvicorn httpx huggingface-hub
RUN uv pip freeze --python /opt/inference/bin/python > /opt/inference/vllm-resolved.txt
# Keep vLLM's resolved FlashInfer package. CUBIN is optional; its releases may not match Python post-releases.
# Runtime JIT additionally requires a compatible CUDA toolkit; imports alone do not prove kernel availability.
# Do not force FlashInfer on hosts lacking its runtime requirements.
ENV PATH=/opt/inference/bin:$PATH
# Validate the resolved CUDA stack without requiring a GPU on the CI runner.
RUN /opt/inference/bin/python -c "import torch, triton, flashinfer; from importlib.metadata import version; assert torch.version.cuda, 'CUDA-enabled PyTorch required'; print('CUDA:', torch.version.cuda, 'Torch:', torch.__version__, 'Triton:', triton.__version__, 'FlashInfer:', version('flashinfer-python'))" && uv pip check --python /opt/inference/bin/python && uv pip freeze --python /opt/inference/bin/python > /opt/inference/installed-dependencies.txt
RUN /opt/inference/bin/python -c "import sysconfig, pathlib; p = pathlib.Path(sysconfig.get_path('include')) / 'Python.h'; assert p.is_file(), p" && printf '#include <Python.h>\n' | gcc -x c -fsyntax-only -I"$(/opt/inference/bin/python -c 'import sysconfig; print(sysconfig.get_path("include"))')" -
ARG N8N_VERSION=1.123.111
RUN npm install -g --omit=dev n8n@${N8N_VERSION} && n8n --version
COPY scripts/ /opt/stack/scripts/
RUN chmod +x /opt/stack/scripts/*.sh
COPY start.sh /opt/stack/start.sh
COPY gateway.py prepare_model.py /opt/stack/
COPY supervisord.conf /etc/supervisor/stack.conf
RUN chmod +x /opt/stack/start.sh
RUN mkdir -p /workspace/logs && /usr/bin/python3 -c "from supervisor.options import ServerOptions; o=ServerOptions(); o.realize(['-c','/etc/supervisor/stack.conf']); import shlex; [shlex.split(p.command) for p in o.process_group_configs for p in p.process_configs]"
# Fail the image build on missing runtime commands, Python imports or inconsistent dependencies.
RUN uv pip check --python /opt/inference/bin/python && \
    /opt/inference/bin/python -c "import torch, triton, vllm, transformers, huggingface_hub, fastapi, uvicorn, httpx; import sys; sys.path.insert(0, '/opt/stack'); import gateway, prepare_model" && \
    /opt/inference/bin/python -c "from importlib.metadata import version; print('vLLM', version('vllm'))" && \
    /opt/inference/bin/python -c "import torch, triton, importlib.util; print('PyTorch:', torch.__version__, 'CUDA build:', torch.version.cuda, 'Triton:', triton.__version__); assert torch.version.cuda is not None, 'CPU-only PyTorch cannot serve NVIDIA GPU models'; print('FlashInfer:', importlib.util.find_spec('flashinfer') is not None)" && \
    ninja --version && gcc --version && \
    python3 -c "import sqlite3, ctypes, ssl, tempfile" && \
    bash -ec 'for cmd in curl gcc g++ make ninja ollama node npm n8n pg_config pg_isready psql createdb runuser supervisord findmnt realpath stat mktemp sha256sum tar zstd; do command -v "$cmd"; done; for cmd in postgres initdb; do test -x "$(pg_config --bindir)/$cmd"; done; test -f /usr/local/bin/docker-entrypoint.sh; for f in /opt/stack/start.sh /opt/stack/scripts/*.sh; do bash -n "$f"; done' && \
    ollama --version && n8n --version
ENV VECTOR_DB=qdrant QDRANT_ENDPOINT=http://127.0.0.1:6333 QDRANT__SERVICE__HOST=127.0.0.1 QDRANT__STORAGE__STORAGE_PATH=/workspace/qdrant/storage QDRANT__TELEMETRY_DISABLED=true
ENV MODEL_CONTEXT=32768 ENABLE_OLLAMA_FALLBACK=true OLLAMA_NO_CLOUD=1 DISABLE_TELEMETRY=true STORAGE_DIR=/workspace/anythingllm/storage HF_HOME=/workspace/huggingface OLLAMA_MODELS=/workspace/ollama/models OLLAMA_HOST=127.0.0.1:11434 OLLAMA_NUM_PARALLEL=1 OLLAMA_MAX_LOADED_MODELS=1 LLM_PROVIDER=generic-openai GENERIC_OPEN_AI_BASE_PATH=http://127.0.0.1:4000/v1 GENERIC_OPEN_AI_MODEL_PREF=nemotron GENERIC_OPEN_AI_MODEL_TOKEN_LIMIT=32768
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s CMD curl -fsS -H "api-key: ${QDRANT_API_KEY:-}" "${QDRANT_ENDPOINT%/}/collections" && curl -fsS http://127.0.0.1:4000/health | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("model_ready") else 1)' && curl -fsS http://127.0.0.1:3001/ >/dev/null && curl -fsS http://127.0.0.1:5678/healthz/readiness >/dev/null && ( [ "${POSTGRES_MODE:-local}" = external ] || pg_isready -h /tmp -p 5432 -U postgres ) || exit 1
ENV N8N_USER_FOLDER=/workspace/n8n N8N_LISTEN_ADDRESS=127.0.0.1 N8N_PORT=5678 N8N_DIAGNOSTICS_ENABLED=false N8N_PERSONALIZATION_ENABLED=false N8N_ENFORCE_SETTINGS_FILE_PERMISSIONS=true
EXPOSE 3001
ENTRYPOINT ["/opt/stack/start.sh"]

# Primary Open WebUI image. The pinned legacy base provides the known build environment; its UI is never started by this target.
FROM legacy AS openwebui
ARG OPEN_WEBUI_VERSION=0.14.3
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libsm6 libxext6 libsndfile1 && rm -rf /var/lib/apt/lists/*
# Keep the WebUI interpreter and CPU PyTorch separate from the GPU inference venv.
RUN uv venv --python 3.12 /opt/openwebui && \
    uv pip install --no-cache --python /opt/openwebui/bin/python --index-url https://download.pytorch.org/whl/cpu "torch==2.9.1" && \
    uv pip install --no-cache --python /opt/openwebui/bin/python "open-webui[postgres]==${OPEN_WEBUI_VERSION}" "qdrant-client==1.20.0" && \
    uv pip check --python /opt/openwebui/bin/python && \
    /opt/openwebui/bin/python -c "import torch, sentence_transformers, qdrant_client; assert torch.version.cuda is None, 'Open WebUI must use CPU PyTorch'" && \
    uv pip freeze --python /opt/openwebui/bin/python > /opt/openwebui/installed-dependencies.txt
# Cache public embedding weights at build time, not at a sensitive-document session.
# The release's default and auxiliary embedding models are kept separate from vLLM.
RUN HF_HOME=/opt/openwebui-models SENTENCE_TRANSFORMERS_HOME=/opt/openwebui-models TIKTOKEN_CACHE_DIR=/opt/openwebui-models/tiktoken CUDA_VISIBLE_DEVICES="" \
    /opt/openwebui/bin/python -c "from sentence_transformers import SentenceTransformer; import tiktoken; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2', device='cpu', trust_remote_code=False); SentenceTransformer('TaylorAI/bge-micro-v2', device='cpu', trust_remote_code=False); tiktoken.get_encoding('cl100k_base')"
COPY supervisord-openwebui.conf /etc/supervisor/openwebui.conf
RUN /opt/openwebui/bin/open-webui serve --help >/dev/null && \
    STACK_ENABLE_QDRANT=false STACK_ENABLE_POSTGRES=false STACK_ENABLE_N8N=false /usr/bin/python3 -c "from supervisor.options import ServerOptions; o=ServerOptions(); o.realize(['-c','/etc/supervisor/openwebui.conf'])"
# Run a real offline application boot/auth/model-list smoke test with a synthetic gateway.
RUN --network=none /bin/bash /opt/stack/scripts/smoke-openwebui.sh
ENV OPEN_WEBUI_DATA_DIR=/workspace/openwebui/data OPEN_WEBUI_PORT=8080 STACK_ENABLE_QDRANT=false STACK_ENABLE_POSTGRES=false STACK_ENABLE_N8N=false NEMOTRON_ENGINE=vllm DEEPSEEK_ENGINE=vllm ENABLE_OLLAMA_FALLBACK=false STACK_DEFAULT_MODEL=nemotron
HEALTHCHECK --interval=30s --timeout=15s --start-period=180s CMD /bin/bash /opt/stack/scripts/health-openwebui.sh
EXPOSE 8080
ENTRYPOINT ["/opt/stack/scripts/start-openwebui-stack.sh"]

FROM openwebui AS default
