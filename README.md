# RunPod AI stack

AnythingLLM with two independently selectable model families, vLLM preferred and optional same-family Ollama startup fallback. No cloud inference. Builds and CPU tests do not establish A40 compatibility.

## Deploy from dashboard

Image: `ghcr.io/zero140200/runpod-ai-stack:latest`. Prefer an immutable tag/digest for deployment and verify the build first. Use one NVIDIA A40, HTTP port 3001 only. Never expose ports 4000, 8000 or 11434. Preserve the existing volume. Recommend 100 GB container disk for verified local model staging, plus sufficient persistent space for model mirrors and existing data. The gateway logs an explicit local-space error if staging will not fit. Container-local data is temporary.

Select Generic OpenAI, base URL `http://127.0.0.1:4000/v1`, model `nemotron` or `deepseek`, context 32768. This default requires live GPU validation; if either engine cannot allocate the context on the A40, set MODEL_CONTEXT and the AnythingLLM context to 16384. The obsolete alias `litigation` is rejected. Saved UI and workspace preferences can override the template's initial selection. Do not change them on startup if already valid. Initial default is not a preferred model. See config/models.env.example; the existing correct environment variables work without adding the optional settings.

1. Send an ordinary chat message without @agent. Cold start returns a loading error immediately while a background task prepares the engine.
2. In RunPod logs look for `Verified complete checkpoint` then `Active engine=... model=...`. On a failed preferred startup, logs identify fallback. Wait for explicit readiness before retrying. If both engines fail, check the terminal error and do not repeatedly retry.
3. Test the identical prompt on both models. The previous engine is stopped before switching. DeepSeek agent tool calling is explicitly unsupported by default; do not use @agent with it. Nemotron's parser is configured but must still be tested.
4. Test a harmless uploaded document, retrieval and restart persistence before using private data.

## Model storage and failure handling

The observed global FUSE cache produced invalid model JSON. The gateway now resolves a specific Hub revision, downloads required files to a managed local directory, verifies remote sizes and Git-object or LFS hashes, validates model JSON and shard references, and launches vLLM from that validated local path. Verified files are mirrored under `HF_HOME/verified-snapshots-v1` and reused only after hash verification. Old caches are not deleted. If writing the mirror fails, the local copy remains usable; files may need downloading again. The default revisions are the revisions observed in the startup logs; actual checkpoint and GPU compatibility remain untested.

If vLLM cannot initialize a default checkpoint, the gateway attempts the same family via the local Ollama tag (different quantization, not identical weights). No fallback on a rejected request or partial streamed response, no automatic switch to the other model, no cloud models. Custom checkpoint overrides and explicit Ollama selection do not trigger automatic fallback. Switch back to vLLM on a fresh model load; disable fallback with ENABLE_OLLAMA_FALLBACK=false. Ollama works in managed local storage and copies verified blobs/manifest via `OLLAMA_MODELS/verified-cache-v1`. Log and HTTP response headers identify the actual engine. Never assume outputs from different quantizations are identical.

## Database and vector storage

Keep the working `STORAGE_DIR=/workspace/anythingllm/storage` mapping if the same volume is attached. Workspace persistence passed the user's restart test. Basic SQLite checks do not prove all filesystem support. The startup rename-no-replace probe reports potential LanceDB incompatibility; the user's global volume already logged a LanceDB commit rename error. Do not rely on document indexing on it until validated. Recommended solution is a compatible POSIX network volume in the A40's data center, with a planned offline copy/backup and verified restoration. If attaching both network and global volumes, check the mount paths; default global mount may move to /workspace-global. Never point AnythingLLM at a new empty directory without preserving and migrating existing state. This image does not silently move or delete user data, or switch vector DB providers. Global volume can remain a model-cache/backup store, subject to readback verification.

## Privacy and testing

Disable telemetry, ensure AnythingLLM authentication and private access before any upload. Never upload case materials to GitHub. No prompt or response is intentionally logged by the gateway. Use only synthetic files in validation, confirm application logging and network security separately. Treat every legal claim and citation as unverified until checked against the record and authoritative law. Preserve exact model identity.

Run `python -m unittest discover -s tests -v` and syntax checks. CI must build and publish successfully; live tests must cover two model loads, same-family fallback, streaming, tool support, database/workspace persistence, indexing/retrieval and restart. vLLM is pinned to the observed 0.35.0 version; the base image, Ollama and transitive dependencies remain unpinned.

## Backups

Stop application writes and use offline volume maintenance. Run scripts/backup.sh with CONFIRM_OFFLINE=yes and a separate trusted destination. Restore only trusted archives into empty storage. Encrypt backups externally and test recovery.
