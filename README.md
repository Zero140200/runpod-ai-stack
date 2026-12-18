# RunPod AI stack
Private AnythingLLM deployment with manually selected Nemotron and DeepSeek, vLLM and Ollama support, and serialized gateway. Both streaming and non-streaming requests use direct OpenAI-compatible proxying. No cloud LLM is configured.

## Deployment (not yet GPU validated)
Image: ghcr.io/zero140200/runpod-ai-stack:latest. Use private registry credentials with read:packages, never commit credentials. Suggested 80 GB container disk, 250 GB network volume at /workspace, expose only HTTP 3001. Keep 4000, 8000 and 11434 private. Configure AnythingLLM authentication before uploading data; restrict access via trusted private access controls. Do not assume a proxy URL is private. Use native embeddings and LanceDB, verify UI settings and persistence. Never upload case files to GitHub.

Select nemotron or deepseek in AnythingLLM Generic OpenAI settings, using http://127.0.0.1:4000/v1. The initial UI default is nemotron, not a routing priority; change any persisted litigation model setting manually. Both aliases default to vLLM using candidate 4-bit AWQ checkpoints cached under /workspace/huggingface. These third-party checkpoints are not yet A40 validated. Configure NEMOTRON_ENGINE and DEEPSEEK_ENGINE independently to use Ollama instead; remove or replace the corresponding MODEL override when changing engines. Ollama weights are cached under /workspace/ollama/models. See config/models.env.example. Switching stops the previous engine before loading the selected model. No automatic fallback. First use can take substantial time. GPU compatibility, model tags, reasoning/tool-call parsing and UI switching require live validation. Never enable remote model code without reviewing it.

## Dashboard-only model warmup
Select a model and send an ordinary chat (without @agent). The first request can return HTTP 503 while background loading continues. Wait for `Active engine=... model=...` in RunPod logs before retrying. DeepSeek R1 Distill is ordinary-chat only by default; use Nemotron for agent tools pending GPU validation. No automatic model substitution.

## Explicit model warmup
Use a terminal inside the pod before sending a chat:
```sh
curl -fsS -X POST http://127.0.0.1:4000/warmup/nemotron
curl -fsS http://127.0.0.1:4000/health
```
Poll health until model is nemotron, engine_running is true, warming_up is false and warmup_error is null. To switch, repeat with /warmup/deepseek and select deepseek in AnythingLLM. The warmup endpoint is internal only. Do not expose port 4000 publicly. Agent tool calling remains unvalidated; test plain chat first.

Use a POSIX-compatible network volume for live state and model caches. Startup probes chmod and rename; these are basic checks, not proof of full filesystem compatibility. Preserve existing data before migration. Object-backed global volumes are unsuitable for the observed Ollama chmod failure.

## Backups
Stop application writes and use offline volume maintenance. Run scripts/backup.sh with CONFIRM_OFFLINE=yes and a separate trusted destination. Restore only trusted archives into empty storage. Encrypt backups externally and test recovery.

## Validation
CI checks syntax, builds and tests gateway routes without GPU. Real GPU tests must cover startup, authentication, both engines, failure injection, explicit model switching and no fallback, storage persistence and model quality. Do not use sensitive records before validation. Base image and dependency versions are not yet fully pinned; capture resolved versions before production.

## Legal workflow
Treat model output as unverified. Require source file and page references, distinguish allegations from verified evidence, verify legal authorities independently, and never invent missing citations. Record model identity and review any interrupted output.
