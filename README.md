# RunPod AI stack

AnythingLLM with two independently selectable model families, vLLM preferred and optional same-family Ollama startup fallback. No cloud inference. Builds and CPU tests do not establish A40 compatibility.

## Deploy from dashboard

Image: `ghcr.io/zero140200/runpod-ai-stack:latest`. Prefer an immutable tag/digest for deployment and verify the build first. Use one NVIDIA A40, HTTP port 3001; optionally 5678 for n8n via HTTPS with authentication. Never expose ports 4000, 8000 or 11434. Preserve the existing volume. Recommend 100 GB container disk for verified local model staging, plus sufficient persistent space for model mirrors and existing data. The gateway logs an explicit local-space error if staging will not fit. Container-local data is temporary.

Select Generic OpenAI, base URL `http://127.0.0.1:4000/v1`, model `nemotron` or `deepseek`, context 32768. This default requires live GPU validation; if either engine cannot allocate the context on the A40, set MODEL_CONTEXT and the AnythingLLM context to 16384. The obsolete alias `litigation` is rejected. Saved UI and workspace preferences can override the template's initial selection. Do not change them on startup if already valid. Initial default is not a preferred model. See config/models.env.example; the existing correct environment variables work without adding the optional settings.

1. Send an ordinary chat message without @agent. Cold start returns a loading error immediately while a background task prepares the engine.
2. In RunPod logs look for `Verified complete checkpoint` then `Active engine=... model=...`. On a failed preferred startup, logs identify fallback. Wait for explicit readiness before retrying. If both engines fail, check the terminal error and do not repeatedly retry.
3. Test the identical prompt on both models. The previous engine is stopped before switching. DeepSeek agent tool calling is explicitly unsupported by default; do not use @agent with it. Nemotron's parser is configured but must still be tested.
4. Test a harmless uploaded document, retrieval and restart persistence before using private data.

## Model storage and failure handling

The observed global FUSE cache produced invalid model JSON. The gateway now resolves a specific Hub revision, downloads required files to a managed local directory, verifies remote sizes and Git-object or LFS hashes, validates model JSON and shard references, and launches vLLM from that validated local path. Verified files are mirrored under `HF_HOME/verified-snapshots-v1` and reused only after hash verification. Old caches are not deleted. If writing the mirror fails, the local copy remains usable; files may need downloading again. The default revisions are the revisions observed in the startup logs; actual checkpoint and GPU compatibility remain untested.

If vLLM cannot initialize a default checkpoint, the gateway attempts the same family via the local Ollama tag (different quantization, not identical weights). No fallback on a rejected request or partial streamed response, no automatic switch to the other model, no cloud models. Custom checkpoint overrides and explicit Ollama selection do not trigger automatic fallback. Switch back to vLLM on a fresh model load; disable fallback with ENABLE_OLLAMA_FALLBACK=false. Ollama works in managed local storage and copies verified blobs/manifest via `OLLAMA_MODELS/verified-cache-v1`. Log and HTTP response headers identify the actual engine. Never assume outputs from different quantizations are identical.

## Database and vector storage

Keep the working `STORAGE_DIR=/workspace/anythingllm/storage` mapping if the same volume is attached. Workspace persistence passed the user's restart test. Basic SQLite checks do not prove all filesystem support. The startup rename-no-replace probe runs only when LanceDB is selected and reports potential incompatibility; the user's global volume already logged a LanceDB commit rename error. Do not rely on document indexing on it until validated. Recommended solution is a compatible POSIX network volume in the A40's data center, with a planned offline copy/backup and verified restoration. If attaching both network and global volumes, check the mount paths; default global mount may move to /workspace-global. Never point AnythingLLM at a new empty directory without preserving and migrating existing state. Existing saved vector DB preferences are preserved; this image defaults new configurations to Qdrant. No existing vectors are migrated or deleted. Global volume can remain a model-cache/backup store, subject to readback verification.

## Privacy and testing

Disable telemetry, ensure AnythingLLM authentication and private access before any upload. Never upload case materials to GitHub. No prompt or response is intentionally logged by the gateway. Use only synthetic files in validation, confirm application logging and network security separately. Treat every legal claim and citation as unverified until checked against the record and authoritative law. Preserve exact model identity.

Run `python -m unittest discover -s tests -v` and syntax checks. CI must build and publish successfully; live tests must cover two model loads, same-family fallback, streaming, tool support, database/workspace persistence, indexing/retrieval and restart. vLLM is pinned to the observed 0.35.0 version; the base image, Ollama and transitive dependencies remain unpinned.

## Backups

Stop application writes and use offline volume maintenance. Run scripts/backup.sh with CONFIRM_OFFLINE=yes and a separate trusted destination. Restore only trusted archives into empty storage. Encrypt backups externally and test recovery.

## Qdrant

Qdrant defaults to local mode under Supervisor, bound to loopback, with storage at `/workspace/qdrant/storage`. Local mode rejects detected NFS, FUSE, CIFS and SMB filesystems. For incompatible storage, provision a persistent external Qdrant service, migrate existing vectors or re-embed from preserved documents, then set `QDRANT_MODE=external`, `QDRANT_ENDPOINT` to the private HTTPS endpoint and `QDRANT_API_KEY` privately. Verify saved AnythingLLM settings match. Do not expose Qdrant ports or delete the old data. Set `VECTOR_DB=qdrant` and `QDRANT_ENDPOINT=http://127.0.0.1:6333` in the template; existing AnythingLLM settings may override defaults. Back up the existing volume offline before selecting Qdrant in AnythingLLM. Re-embed documents into Qdrant and verify retrieval and restart persistence; existing LanceDB vectors are not automatically migrated. Do not expose ports 6333 or 6334. Back up the Qdrant directory separately while Qdrant is stopped, in addition to the existing AnythingLLM backup. Hybrid retrieval and reranking are not enabled by this integration. Use a compatible POSIX filesystem; live storage compatibility must be tested.

## n8n and PostgreSQL (experimental)
Expose HTTP port 5678 through the authenticated HTTPS RunPod proxy and immediately create the n8n owner account. Do not expose PostgreSQL port 5432. PostgreSQL data lives in `/workspace/postgresql/data`; n8n settings, generated encryption key and database password live under `/workspace/n8n` (including hidden files). Preserve both directories together. Use PostgreSQL-compatible storage; startup fails if required permissions are unavailable. The offline backup script includes local PostgreSQL and n8n directories; external databases require separate backups. Use offline backups or PostgreSQL logical dumps plus n8n settings backups. Set WEBHOOK_URL and N8N_EDITOR_BASE_URL to the HTTPS proxy URL for webhook use. Workflows may call `http://127.0.0.1:4000/v1` with model alias `nemotron` or `deepseek`. No workflows are preinstalled. Schedules run only while the pod is active. Validate service startup and persistence before production use.

### Storage compatibility and external PostgreSQL

The default local PostgreSQL path is not suitable for volumes that reject chown or required database filesystem operations. Set POSTGRES_STORAGE_ROOT only to a verified persistent compatible filesystem, or provision an external persistent PostgreSQL database and set POSTGRES_MODE=external, DB_POSTGRESDB_HOST, DB_POSTGRESDB_DATABASE, DB_POSTGRESDB_USER and DB_POSTGRESDB_PASSWORD privately. TLS verification defaults to enabled. Migrate existing data explicitly before switching; never use an empty external database as a substitute for migration. Preserve n8n encryption settings and credentials. Qdrant's network filesystem warning remains a deployment blocker until compatible storage or a separately managed Qdrant service is validated. Do not expose database ports. Gateway /health reports configured context and model readiness separately; configured context is not proof of GPU capacity.

### Health and recovery

Container health now requires configured Qdrant readiness, gateway model readiness, n8n readiness and, in local PostgreSQL mode, pg_isready. Gateway liveness is separate from model readiness because model switching can take minutes. Check /health on loopback for model_ready and configured_context. Offline backup archives include local database directories and n8n settings; they contain secrets and must be encrypted and access restricted. The restore script requires a new staging directory as its second argument and never restores directly into live storage. Verify staged data and migrate explicitly. Never treat an ephemeral container directory as persistent database storage.
