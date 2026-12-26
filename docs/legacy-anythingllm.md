# Historical AnythingLLM rollback reference

**Archived instructions, not the primary deployment.**

# RunPod AI stack

AnythingLLM with two independently selectable model families, vLLM preferred and optional same-family Ollama startup fallback. No cloud inference. Builds and CPU tests do not establish A40 compatibility.

## Deploy from dashboard

Image: use the previously verified immutable legacy digest or a published manual rollback tag `ghcr.io/zero140200/runpod-ai-stack:anythingllm-legacy`. The `:latest` tag is reserved for Open WebUI after the cutover. Prefer an immutable tag/digest for deployment and verify the build first. Use one NVIDIA A40 and expose HTTP port 3001 only, after ensuring application authentication is configured. RunPod's HTTPS proxy is publicly accessible; HTTPS alone does not authenticate users. Keep n8n port 5678 private. Never expose ports 4000, 8000 or 11434. Before testing the CUDA 13.x image, verify the host NVIDIA driver is compatible (at least R580 for CUDA 13.x minor-version compatibility). Preserve the existing volume. Recommend 100 GB container disk for verified local model staging, plus sufficient persistent space for model mirrors and existing data. The gateway logs an explicit local-space error if staging will not fit. Container-local data is temporary.

Select Generic OpenAI, base URL `http://127.0.0.1:4000/v1`, model `nemotron` or `deepseek`, context 32768. This default requires live GPU validation; if either engine cannot allocate the context on the A40, set MODEL_CONTEXT and the AnythingLLM context to 16384. The obsolete alias `litigation` is rejected. Saved UI and workspace preferences can override the template's initial selection. Do not change them on startup if already valid. Initial default is not a preferred model. See config/models.env.example; the existing correct environment variables work without adding the optional settings.

1. Send an ordinary chat message without @agent. Cold start waits up to 30 seconds for the requested model before returning a loading error while background preparation continues.
2. In RunPod logs look for `Verified complete checkpoint` then `Active engine=... model=...`. On a failed preferred startup, logs identify fallback. Wait for explicit readiness before retrying. If both engines fail, check the terminal error and do not repeatedly retry.
3. Test the identical prompt on both models. The previous engine is stopped before switching. DeepSeek agent tool calling is explicitly unsupported by default; do not use @agent with it. Nemotron's parser is configured but must still be tested.
4. Test a harmless uploaded document, retrieval and restart persistence before using private data.

## Model storage and failure handling

The observed global FUSE cache produced invalid model JSON. The gateway now resolves a specific Hub revision, downloads required files to a managed local directory, verifies remote sizes and Git-object or LFS hashes, validates model JSON and shard references, and launches vLLM from that validated local path. Verified files are mirrored under `HF_HOME/verified-snapshots-v1` and reused only after hash verification. Old caches are not deleted. If writing the mirror fails, the local copy remains usable; files may need downloading again. The default revisions are the revisions observed in the startup logs; actual checkpoint and GPU compatibility remain untested.

If vLLM cannot initialize a default checkpoint, the gateway attempts the same family via the local Ollama tag (different quantization, not identical weights). No fallback on a rejected request or partial streamed response, no automatic switch to the other model, no cloud models. Custom checkpoint overrides and explicit Ollama selection do not trigger automatic fallback. Switch back to vLLM on a fresh model load; disable fallback with ENABLE_OLLAMA_FALLBACK=false. Ollama works in managed local storage and copies verified blobs/manifest via `OLLAMA_MODELS/verified-cache-v1`. Log and HTTP response headers identify the actual engine. Never assume outputs from different quantizations are identical.

## Database and vector storage

Keep the working `STORAGE_DIR=/workspace/anythingllm/storage` mapping if the same volume is attached. Workspace persistence passed the user's restart test. Basic SQLite checks do not prove all filesystem support. The startup rename-no-replace probe runs only when LanceDB is selected and reports potential incompatibility; the user's global volume already logged a LanceDB commit rename error. Do not rely on document indexing on it until validated. For local Qdrant, use a verified compatible persistent block filesystem, not an NFS network volume. If unavailable, use a private external Qdrant instance with supported durable storage. Plan an offline backup, explicit migration and verified restoration. If attaching both network and global volumes, check the mount paths; default global mount may move to /workspace-global. Never point AnythingLLM at a new empty directory without preserving and migrating existing state. Existing saved vector DB preferences are preserved; this image defaults new configurations to Qdrant. No existing vectors are migrated or deleted. Global volume can remain a model-cache/backup store, subject to readback verification.

## Privacy and testing

Disable telemetry, ensure AnythingLLM authentication and private access before any upload. Never upload case materials to GitHub. No prompt or response is intentionally logged by the gateway. Use only synthetic files in validation, confirm application logging and network security separately. Treat every legal claim and citation as unverified until checked against the record and authoritative law. Preserve exact model identity.

Run `python -m unittest discover -s tests -v` and syntax checks. CI must build and publish successfully; live tests must cover two model loads, same-family fallback, streaming, tool support, database/workspace persistence, indexing/retrieval and restart. vLLM is pinned to the observed 0.35.0 version; the base image, Ollama and transitive dependencies remain unpinned.

## Backups

Stop application writes and use offline volume maintenance. Run scripts/backup.sh with CONFIRM_OFFLINE=yes and a separate trusted destination. Restore only trusted archives into empty storage. Encrypt backups externally and test recovery.

## Qdrant

Qdrant defaults to local mode under Supervisor, bound to loopback, with storage at `/workspace/qdrant/storage`. Local mode rejects detected NFS, FUSE, CIFS and SMB filesystems. For incompatible storage, provision a persistent external Qdrant service, migrate existing vectors or re-embed from preserved documents, then set `QDRANT_MODE=external`, `QDRANT_ENDPOINT` to the private HTTPS endpoint and `QDRANT_API_KEY` privately. Verify saved AnythingLLM settings match. Do not expose Qdrant ports or delete the old data. Set `VECTOR_DB=qdrant` and `QDRANT_ENDPOINT=http://127.0.0.1:6333` in the template; existing AnythingLLM settings may override defaults. Back up the existing volume offline before selecting Qdrant in AnythingLLM. Re-embed documents into Qdrant and verify retrieval and restart persistence; existing LanceDB vectors are not automatically migrated. Do not expose ports 6333 or 6334. Back up the Qdrant directory separately while Qdrant is stopped, in addition to the existing AnythingLLM backup. Hybrid retrieval and reranking are not enabled by this integration. Use a compatible POSIX filesystem; live storage compatibility must be tested.

## n8n and PostgreSQL (experimental)
n8n defaults to loopback (`N8N_LISTEN_ADDRESS=127.0.0.1`); keep port 5678 out of the RunPod HTTP and TCP port lists. Remove any existing template override that binds n8n to all interfaces. The RunPod HTTPS proxy does not restrict who can reach a published endpoint. Complete owner setup over a private, authenticated connection (for example, a separately configured SSH tunnel) before entering credentials or sensitive data. Do not expose the owner-setup screen or unprotected webhooks. Only change the bind address if a separate authenticated access layer has been configured and verified. The bundled n8n pin is updated within the 1.123 release branch; build validation is not a complete security audit. Do not expose PostgreSQL port 5432. PostgreSQL data lives in `/workspace/postgresql/data`; n8n settings, generated encryption key and database password live under `/workspace/n8n` (including hidden files). Preserve both directories together. Use PostgreSQL-compatible storage; startup fails if required permissions are unavailable. The offline backup script includes local PostgreSQL and n8n directories; external databases require separate backups. Use offline backups or PostgreSQL logical dumps plus n8n settings backups. Set `WEBHOOK_URL` and `N8N_EDITOR_BASE_URL` only to the verified protected deployment URLs if needed; do not enable public webhooks as part of initial setup. Workflows may call `http://127.0.0.1:4000/v1` with model alias `nemotron` or `deepseek`. No workflows are preinstalled. Schedules run only while the pod is active. Validate service startup and persistence before production use.

### Storage compatibility and external PostgreSQL

The default local PostgreSQL path is not suitable for volumes that reject chown or required database filesystem operations. Set POSTGRES_STORAGE_ROOT only to a verified persistent compatible filesystem, or provision an external persistent PostgreSQL database and set POSTGRES_MODE=external, DB_POSTGRESDB_HOST, DB_POSTGRESDB_DATABASE, DB_POSTGRESDB_USER and DB_POSTGRESDB_PASSWORD privately. TLS verification defaults to enabled. Migrate existing data explicitly before switching; never use an empty external database as a substitute for migration. Preserve n8n encryption settings and credentials. Qdrant's network filesystem warning remains a deployment blocker until compatible storage or a separately managed Qdrant service is validated. Do not expose database ports. Gateway /health reports configured context and model readiness separately; configured context is not proof of GPU capacity.

### Health and recovery

For a chat `fetch failed` error, run `supervisorctl -c /etc/supervisor/stack.conf status`, `curl --noproxy '*' -fsS http://127.0.0.1:4000/v1/models` and `curl --noproxy '*' -fsS http://127.0.0.1:4000/health` inside the pod. The model list only establishes gateway connectivity. Wait for `Inference readiness probe passed` and `Active engine` before sending chat. Check the saved Generic OpenAI base URL and model alias if the gateway is healthy. A successful readiness probe is not a full streaming, retrieval or persistence test.


Container health now requires configured Qdrant readiness, gateway model readiness, n8n readiness and, in local PostgreSQL mode, pg_isready. Gateway liveness is separate from model readiness because model switching can take minutes. Check /health on loopback for model_ready and configured_context. Offline backup archives include local database directories and n8n settings; they contain secrets and must be encrypted and access restricted. The restore script requires a new staging directory as its second argument and never restores directly into live storage. Verify staged data and migrate explicitly. Never treat an ephemeral container directory as persistent database storage.

### Database startup troubleshooting
Qdrant is launched by a standalone shell script to avoid Supervisor inline semicolon parsing. If local Qdrant rejects the mounted filesystem, use compatible persistent block storage or a private HTTPS Qdrant endpoint and migrate existing collections explicitly. PostgreSQL ownership failures on network storage cannot be repaired by a Docker rebuild: configure a compatible persistent `POSTGRES_STORAGE_ROOT` or provision external PostgreSQL with TLS and the documented credentials. Never delete existing data or switch to ephemeral database storage as a workaround. n8n remains dependent on PostgreSQL readiness. AnythingLLM fails closed by default when its selected Qdrant backend is unavailable (`STACK_REQUIRE_VECTOR_READY=true`). Set `STACK_REQUIRE_VECTOR_READY=false` only for explicit UI recovery, without changing existing vector settings. Recovery access is not proof that embedding or retrieval works; restore the configured backend and return to the default before production use.

### FlashInfer and database deployment
The image retains the FlashInfer Python package resolved by vLLM; it does not install a pinned flashinfer-cubin package or guarantee nvcc availability. The observed A40 startup used FlashAttention 2 and fallback sampling with FlashInfer kernels disabled. A compatible CUDA toolkit or matching precompiled kernels and live GPU tests are required before claiming FlashInfer acceleration.
For a network volume that rejects PostgreSQL ownership changes, set `POSTGRES_MODE=external` and configure the private TLS database connection, or mount a compatible persistent block filesystem and set `POSTGRES_STORAGE_ROOT`. For unsupported Qdrant storage, set `QDRANT_MODE=external`, `QDRANT_ENDPOINT` to the private HTTPS endpoint and supply `QDRANT_API_KEY` privately, or mount compatible persistent block storage. Update saved AnythingLLM Qdrant settings to match the endpoint after migrating collections. No automatic migration or ephemeral fallback is performed. Do not expose database ports publicly.

## Corrective audit deployment gate

NFS is not a supported live Qdrant data directory. Use a separately provisioned private HTTPS Qdrant instance with compatible durable storage, or a compatible persistent block mount. Do not use disposable mode for production. Migrate existing collections explicitly and verify retrieval before changing the saved AnythingLLM endpoint. PostgreSQL NFS opt-in requires a hard mount and independently verified durable server exports. Do not enable it solely to suppress startup errors. A successful image build is not GPU or RAG acceptance. FlashInfer import success does not establish CUDA JIT availability; the validated alternative sampler may be used, but benchmark it on the target GPU.

### Isolated document retrieval acceptance

Use a fresh disposable test environment, never the existing user volume. If local Qdrant storage is unavailable, `QDRANT_MODE=test-ephemeral` with `QDRANT_TEST_EPHEMERAL_ACK=disposable-only` permits a temporary index only when the existing-vector guard passes. Do not use it for production or to claim durability. First verify the selected vector backend is reachable and AnythingLLM uses it.

Create one synthetic workspace and embed both text files (upload alone is not embedding):

- `intake.txt`: Larkspur intake log: crate OAK-482 was received at 08:42.
- `transfer.txt`: Larkspur transfer note: crate OAK-482 moved to Bay 7 at 09:15. The recipient's name was not recorded.

Ask in Query mode for receipt time, destination and transfer time, and signer. Expect 08:42 citing intake.txt, Bay 7 at 09:15 citing transfer.txt, and unknown signer. Inspect actual source passages, and compare fresh chats on each selected model. A disposable test establishes neither GPU inference nor data durability. Repeat without re-embedding after an authorized restart on the intended persistent backend; verify private access and restore before real files.

The CPU startup tests stub the gateway, Qdrant readiness and filesystem report. They validate the launch/deny decision and do not test an actual database or retrieval.

