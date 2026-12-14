#!/bin/bash
set -euo pipefail
: "${VLLM_MODEL:?Set verified Hugging Face model ID}"
/opt/inference/bin/python -c 'import os; from huggingface_hub import snapshot_download; snapshot_download(repo_id=os.environ["VLLM_MODEL"], revision=os.getenv("VLLM_MODEL_REVISION") or None)'
