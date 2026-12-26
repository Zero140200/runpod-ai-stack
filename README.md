# RunPod AI stack — Open WebUI + vLLM

Primary deployment: **Open WebUI / vLLM / Nemotron / DeepSeek on RunPod**. AnythingLLM is retired from the active application stack; its source, existing storage and previously published image remain for rollback. No live migration is implied by these source changes.

## Selected model configuration

| Alias | Engine | Existing configured checkpoint |
|---|---|---|
| nemotron | vLLM | stelterlab/NVIDIA-Nemotron-3-Nano-30B-A3B-AWQ (third-party quantization; unverified target GPU compatibility) |
| deepseek | vLLM | ai-and-society/DeepSeek-R1-Distill-Qwen-32B-awq (third-party quantization; unverified target GPU compatibility) |

The exact revisions remain in `config/models.env.example` and the gateway defaults. These are the existing configured checkpoints, not a claim that either has passed a target A40 inference test. No silent checkpoint or engine substitution. Model context currently targets 32768 tokens with GPU memory utilization 0.85; adjust only on measured target-GPU capacity. vLLM uses a single active model, not simultaneous 30B/32B allocations. Configure `STACK_DEFAULT_MODEL=nemotron` or `deepseek` for preload. For medical/legal/privacy-sensitive documents, only use source-backed outputs and verify citations independently.

On a RunPod A40, retain the network volume and sufficient local container disk for model staging (prior recommendation 100 GB), compatible NVIDIA driver and CUDA/FlashInfer runtime. Image build success does not certify hardware readiness. Start fresh synthetic chat and retrieval tests before adding private documents.

## Deployment and settings


The default Docker target is Open WebUI **0.14.3**, using an isolated CPU Python environment with a shared single-GPU vLLM gateway. The main workflow builds on PRs without publishing and publishes only from main as `ghcr.io/zero140200/runpod-ai-stack:openwebui`, `openwebui-sha-<commit>` and `:latest` after successful build/smoke tests. These tags must not be used until the matching workflow publishes successfully. The older `:latest` may still resolve to AnythingLLM before cutover. Use the explicit Open WebUI tag and verify the published digest. The legacy target is manual rollback only and its image never overwrites the primary tags. The primary image currently inherits the pinned previously successful AnythingLLM base for build compatibility, but it does not launch AnythingLLM. No CPU build establishes GPU compatibility.

- Keep the existing network volume and offline backup. New UI storage is `/workspace/openwebui/data`; no AnythingLLM workspace data, users, vectors or chats are migrated. Keep the old image digest for rollback. The existing offline backup script includes the new directory.
- Use the primary Open WebUI image and expose only HTTP port **8080** on RunPod (HTTPS proxy). Remove 3001 from the exposed port list for Open WebUI. Do not expose 4000, 8000, 11434, 6333, 5432 or 5678. Inherited image port metadata is not permission to expose endpoints.
- Set the variables from `config/openwebui.env.example` privately. Supply `WEBUI_SECRET_KEY` (stable 32+ random characters), `WEBUI_ADMIN_EMAIL` and a unique 16+ character `WEBUI_ADMIN_PASSWORD` for bootstrap. Never commit the real values. On first successful sign-in change the bootstrap password; on a local DB with an existing user remove the bootstrap credentials from the template, but retain the secret key. First boot fails before exposing the UI if bootstrap credentials are absent. Do not turn off authentication or enable signup to recover access.
- The UI is initialized with **OpenAI-compatible http://127.0.0.1:4000/v1** and one local placeholder key; models are `nemotron` and `deepseek`. Direct Ollama integration is disabled to avoid bypassing the single-GPU gateway. The primary entrypoint enforces **vLLM for both aliases** and disables Ollama fallback; if vLLM fails, troubleshoot the model/engine rather than silently using a different runtime. Select one model at a time on a single GPU. Exact checkpoint and GPU validation remain required; the historical third-party experimental Nemotron AWQ checkpoint has NOT been certified.
- Environment configuration is authoritative for Open WebUI (ENABLE_PERSISTENT_CONFIG=false); ConfigVar settings changed interactively may not survive a restart. Accounts, chats, files and database are separate persistent data, not those settings. Do not reset saved preferences; make deliberate changes in the deployment template. Web search, runtime installers, code execution, remote tool servers and background title/tag/follow-up generation are disabled initially. Offline mode uses pre-cached public CPU embeddings and does not itself constitute network isolation. Review admin access and egress controls before any private upload.
- Initially the independent application SQLite database and Chroma use the WebUI data directory. Disposable write/read/SQLite locking checks do not establish production durability. No private document ingestion before testing retrieval, count and citations, restart persistence and restoration on the mounted filesystem. For an incompatible application DB volume, use a separately provisioned PostgreSQL-compatible service with an explicit verified TLS URL and separate uploads/cache storage; do not reuse or overwrite the old database. For Qdrant, configure a **dedicated** private HTTPS endpoint and key, then test actual collection retrieval and persistence; existing AnythingLLM collections are not migrated.
- Optional local Qdrant/PostgreSQL/n8n services remain in the image but are disabled by default in this UI variant. Enable them only after configuring the compatible storage/external service parameters and private access described above. Local Qdrant on NFS and PostgreSQL ownership failures still require suitable storage or externally managed services; rebuilding cannot repair storage semantics.

### Release acceptance
1. Wait for matching primary build success and its published digest; PR build is not publication. Test on a disposable pod/volume before reusing the existing one. No deployment is implied by a commit.
2. Check actual UI `/health` and sign in over HTTPS. Verify unauthenticated model/chat access is denied; ensure registration remains disabled. Check internal gateway `curl --noproxy '*' -fsS http://127.0.0.1:4000/health` using the pod terminal. A healthy UI alone is not a loaded model. If model is cold, wait until gateway reports model_ready and the intended engine/alias/checkpoint before retrying chat. Test both aliases, normal and streamed chat, and observe actual serving engine. Do not enable tools until tested.
3. Validate with synthetic files, source citations, and restart persistence (synthetic document test in [archived rollback instructions](docs/legacy-anythingllm.md)). Check enabled database services independently. Do not enter private data until authentication, storage and retrieval are verified. A CPU smoke in CI checks offline boot, authentication and fake model discovery, not CUDA, real inference or live RAG.
4. Rollback by deploying the previous legacy digest with its original environment/port and existing AnythingLLM storage. Preserve WebUI data separately. Never delete the network volume.

Reference: https://docs.openwebui.com/reference/env-configuration/ and https://github.com/open-webui/open-webui/tree/v0.14.3.


## Rollback reference

[Historical AnythingLLM configuration and diagnostics](docs/legacy-anythingllm.md) are retained solely for backup/rollback. Do not merge or copy old application databases into the new UI data tree.
