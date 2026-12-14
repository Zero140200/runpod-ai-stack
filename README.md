# RunPod AI stack
Private AnythingLLM deployment with vLLM primary, Ollama fallback and serialized gateway. LiteLLM normalizes non-streaming requests; streaming uses direct OpenAI-compatible proxying. No cloud LLM is configured.

## Deployment (not yet GPU validated)
Image: ghcr.io/zero140200/runpod-ai-stack:latest. Use private registry credentials with read:packages, never commit credentials. Suggested 80 GB container disk, 250 GB network volume at /workspace, expose only HTTP 3001. Keep 4000, 8000 and 11434 private. Configure AnythingLLM authentication before uploading data; restrict access via trusted private access controls. Do not assume a proxy URL is private. Use native embeddings and LanceDB, verify UI settings and persistence. Never upload case files to GitHub.

Set VLLM_MODEL to a verified GPU-compatible checkpoint and OLLAMA_MODEL to a compatible tag; see config/models.env.example. Model loading is lazy. Failback is attempted on the next request after cooldown. Partial streamed answers are not replayed. GPU memory release and model compatibility require real GPU testing.

## Backups
Stop application writes and use offline volume maintenance. Run scripts/backup.sh with CONFIRM_OFFLINE=yes and a separate trusted destination. Restore only trusted archives into empty storage. Encrypt backups externally and test recovery.

## Validation
CI checks syntax, builds and tests gateway routes without GPU. Real GPU tests must cover startup, authentication, both engines, failure injection, failback, storage persistence and model quality. Do not use sensitive records before validation. Base image and dependency versions are not yet fully pinned; capture resolved versions before production.

## Legal workflow
Treat model output as unverified. Require source file and page references, distinguish allegations from verified evidence, verify legal authorities independently, and never invent missing citations. Record model identity and review any interrupted output.
