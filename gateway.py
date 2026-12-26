"""Single-GPU OpenAI-compatible gateway; never switch the selected model.
Only engine startup failures can trigger same-family Ollama fallback.
"""
import asyncio
import logging
import os
from pathlib import Path
import shutil
import signal
import sys
import tempfile
import time
from contextlib import asynccontextmanager

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("engine")
# Suppress HTTP client URLs (including model download or signed URLs).
logging.getLogger("httpx").setLevel(logging.WARNING)
lock = asyncio.Lock()
proc = None
engine = active_model = active_checkpoint = None
stage = None
warmup_task = None
warmup_model = None
warmup_error = None
warmup_failed_at = 0.0
VLLM_CHECKPOINTS = {
    "nemotron": "stelterlab/NVIDIA-Nemotron-3-Nano-30B-A3B-AWQ",
    "deepseek": "ai-and-society/DeepSeek-R1-Distill-Qwen-32B-awq",
}
REVISIONS = {
    "nemotron": "5db3a99a80bbc78bc06c363c607187125205b85d",
    "deepseek": "8f5a1b61a639d854188e8765b0c6dd6095eb375d",
}
OLLAMA_CHECKPOINTS = {"nemotron": "nemotron-3-nano:30b", "deepseek": "deepseek-r1:32b"}


def model_config(alias):
    prefix = alias.upper()
    which = os.getenv(prefix + "_ENGINE", "vllm")
    defaults = VLLM_CHECKPOINTS if which == "vllm" else OLLAMA_CHECKPOINTS
    return which, os.getenv(prefix + "_MODEL", defaults[alias])


MODELS = {alias: model_config(alias) for alias in VLLM_CHECKPOINTS}
timeout = float(os.getenv("ENGINE_START_TIMEOUT", "1800"))
context = os.getenv("MODEL_CONTEXT", "32768")
if not context.isdecimal() or not 1 <= int(context) <= 32768:
    raise ValueError("MODEL_CONTEXT must be an integer between 1 and 32768")


def tool_parser(alias):
    return os.getenv(alias.upper() + "_TOOL_CALL_PARSER", "qwen3_coder" if alias == "nemotron" else "")


def ready(alias):
    return active_model == alias and proc is not None and proc.returncode is None


def busy():
    return warmup_task is not None and not warmup_task.done()


async def terminate(child):
    if child is None:
        return
    # Kill the entire process group, even if the leader has exited.
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        await asyncio.wait_for(child.wait(), 30)
    except asyncio.TimeoutError:
        pass
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    await child.wait()


async def stop():
    global proc, engine, active_model, active_checkpoint, stage
    await terminate(proc)
    proc = engine = active_model = active_checkpoint = None
    if stage is not None:
        shutil.rmtree(stage)
        stage = None


def local_stage():
    # Only this managed temporary directory is ever removed.
    return Path(tempfile.mkdtemp(prefix="runpod-ai-model-", dir="/tmp"))


async def run_child(cmd, env):
    child = await asyncio.create_subprocess_exec(*cmd, env=env, start_new_session=True)
    try:
        if await asyncio.wait_for(child.wait(), timeout) != 0:
            raise RuntimeError("Model preparation command failed")
    finally:
        await terminate(child)


async def start_engine(alias, which, checkpoint):
    global proc, stage, engine, active_model, active_checkpoint
    await stop()
    stage = local_stage()
    env = dict(os.environ)
    env.pop("VLLM_MODEL", None)
    env.update(HF_HOME=str(stage / "hf"), HF_HUB_CACHE=str(stage / "hf/hub"),
               HF_XET_CACHE=str(stage / "hf/xet"), OLLAMA_NO_CLOUD="1",
               OLLAMA_HOST="127.0.0.1:11434", OLLAMA_CONTEXT_LENGTH=context)
    log.info("Starting model=%s engine=%s checkpoint=%s", alias, which, checkpoint)
    if which == "vllm":
        path = Path(checkpoint)
        if path.is_dir():
            from prepare_model import validate_snapshot
            await asyncio.to_thread(validate_snapshot, path)
            path = path.resolve()
        else:
            path = stage / "checkpoint"
            path.mkdir()
            mirror = Path(os.getenv("HF_HOME", "/workspace/huggingface")) / "verified-snapshots-v1"
            rev = os.getenv(alias.upper() + "_REVISION", REVISIONS[alias] if checkpoint == VLLM_CHECKPOINTS[alias] else "")
            await run_child([sys.executable, str(Path(__file__).with_name("prepare_model.py")),
                             checkpoint, str(path), str(mirror), rev], env)
        cmd = ["/opt/inference/bin/vllm", "serve", str(path), "--host", "127.0.0.1",
               "--port", "8000", "--served-model-name", alias, "--max-model-len", context,
               "--gpu-memory-utilization", os.getenv("GPU_MEMORY_UTILIZATION", "0.85"),
               "--tensor-parallel-size", os.getenv("TENSOR_PARALLEL_SIZE", "1"),
               "--disable-log-requests", "--max-num-seqs", "1", "--enforce-eager"]
        quant = os.getenv(alias.upper() + "_QUANTIZATION")
        if quant:
            cmd += ["--quantization", quant]
        parser = tool_parser(alias)
        if parser:
            cmd += ["--enable-auto-tool-choice", "--tool-call-parser", parser]
        reasoning = os.getenv(alias.upper() + "_REASONING_PARSER", "deepseek_r1" if alias == "deepseek" else "nemotron_v3")
        if reasoning:
            cmd += ["--reasoning-parser", reasoning]
        url = "http://127.0.0.1:8000/health"
    elif which == "ollama":
        # Keep Ollama metadata writes off the incompatible global filesystem.
        # Use only known local model tags; no cloud model or external API fallback.
        if checkpoint != OLLAMA_CHECKPOINTS[alias]:
            raise ValueError("Only the configured local same-family Ollama tag is allowed")
        if shutil.disk_usage(stage).free < 28 * 1024**3:
            raise RuntimeError("Ollama needs at least 28 GiB free container staging space")
        env["OLLAMA_MODELS"] = str(stage / "ollama")
        from prepare_model import copy_ollama_snapshot
        ollama_mirror = Path(os.getenv("OLLAMA_MODELS", "/workspace/ollama/models")) / "verified-cache-v1"
        restored = await asyncio.to_thread(copy_ollama_snapshot, ollama_mirror, stage / "ollama", checkpoint)
        if not restored:
            # Only our local temporary directory may contain an incomplete copy.
            shutil.rmtree(stage / "ollama", ignore_errors=True)
        cmd = ["ollama", "serve"]
        url = "http://127.0.0.1:11434/api/tags"
    else:
        raise ValueError("Unsupported engine")
    proc = await asyncio.create_subprocess_exec(*cmd, env=env, start_new_session=True)
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
        while time.monotonic() < deadline:
            if proc.returncode is not None:
                break
            try:
                if (await client.get(url)).is_success:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(2)
        else:
            raise RuntimeError("Engine readiness timed out")
        if proc.returncode is not None:
            raise RuntimeError(f"Engine exited with code {proc.returncode}")
        if which == "ollama":
            if not restored:
                await run_child(["ollama", "pull", checkpoint], env)
                await asyncio.to_thread(copy_ollama_snapshot, stage / "ollama", ollama_mirror, checkpoint, True)
            # Empty-prompt load ensures Ollama actually initializes the model before
            # reporting ready; do not send user data during warmup.
            result = await client.post("http://127.0.0.1:11434/api/generate",
                                       json={"model": checkpoint, "prompt": "", "stream": False},
                                       timeout=timeout)
            result.raise_for_status()
            capability = await client.post("http://127.0.0.1:11434/api/show", json={"model": checkpoint})
            capability.raise_for_status()
    # Verify actual generation before advertising readiness, not just HTTP health.
    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=10), trust_env=False) as probe:
        endpoint = "http://127.0.0.1:8000/v1/chat/completions" if which == "vllm" else "http://127.0.0.1:11434/v1/chat/completions"
        result = await probe.post(endpoint, json={"model": alias if which == "vllm" else checkpoint, "messages": [{"role": "user", "content": "Reply OK."}], "max_tokens": 32, "stream": False})
        result.raise_for_status()
        choices = result.json().get("choices", [])
        if not choices or not isinstance(choices[0].get("message"), dict):
            raise RuntimeError("Inference readiness probe returned no completion")
        log.info("Inference readiness probe passed model=%s engine=%s", alias, which)
    engine, active_model, active_checkpoint = which, alias, checkpoint
    log.info("Active engine=%s model=%s checkpoint=%s", which, alias, checkpoint)


async def start(alias):
    if ready(alias):
        return
    which, checkpoint = MODELS[alias]
    try:
        await start_engine(alias, which, checkpoint)
    except Exception:
        log.exception("Preferred engine startup failed model=%s engine=%s", alias, which)
        await stop()
        if (which != "vllm" or checkpoint != VLLM_CHECKPOINTS[alias]
                or os.getenv("ENABLE_OLLAMA_FALLBACK", "true").lower() not in ("1", "true", "yes")):
            raise
        log.warning("Engine fallback: model=%s vllm -> ollama, same family; different quantization", alias)
        await start_engine(alias, "ollama", OLLAMA_CHECKPOINTS[alias])


@asynccontextmanager
async def lifespan(app):
    # Preload the configured alias on pod startup, without blocking HTTP health checks.
    alias = os.getenv("STACK_DEFAULT_MODEL", os.getenv("GENERIC_OPEN_AI_MODEL_PREF", "nemotron"))
    if os.getenv("PRELOAD_MODEL", "true").lower() in ("1", "true", "yes") and alias in MODELS:
        queue_warmup(alias)
    yield
    if busy():
        warmup_task.cancel()
        await asyncio.gather(warmup_task, return_exceptions=True)
    await stop()


app = FastAPI(lifespan=lifespan)


@app.get("/health")
async def health():
    return {"gateway": "ready", "engine": engine, "model": active_model, "checkpoint": active_checkpoint,
            "engine_running": bool(proc and proc.returncode is None), "model_ready": bool(active_model and ready(active_model)), "configured_context": int(context),
            "warming_up": busy(), "warming_model": warmup_model, "warmup_error": warmup_error}


async def warmup(alias):
    global warmup_error, warmup_failed_at
    async with lock:
        try:
            await start(alias)
        except Exception as exc:
            warmup_error = type(exc).__name__
            warmup_failed_at = time.monotonic()
            log.exception("Model warmup failed model=%s", alias)
            await stop()


def queue_warmup(alias):
    global warmup_task, warmup_error, warmup_model
    warmup_model = alias
    warmup_error = None
    warmup_task = asyncio.create_task(warmup(alias))


def error(status, message, kind):
    return JSONResponse({"error": {"message": message, "type": kind, "code": kind}}, status_code=status)


@app.post("/warmup/{alias}")
async def request_warmup(alias: str):
    if alias not in MODELS:
        return error(400, "Unknown model", "invalid_model")
    if busy():
        return error(409, "Warmup already running", "model_loading")
    queue_warmup(alias)
    return JSONResponse({"requested": alias, "status": "loading"}, status_code=202)


@app.get("/v1/models")
async def models():
    return {"object": "list", "data": [{"id": alias, "object": "model", "owned_by": "local"} for alias in MODELS]}


@app.post("/v1/chat/completions")
async def chat(request: Request):
    try:
        body = await request.json()
    except ValueError:
        return error(400, "Invalid JSON request", "invalid_request")
    if isinstance(body, dict):
        for key in ("max_tokens", "max_completion_tokens"):
            value = body.get(key)
            if value is not None and (type(value) is not int or not 1 <= value < int(context)):
                return error(400, f"{key} must be a positive integer below MODEL_CONTEXT ({context})", "invalid_token_limit")
    alias = body.get("model") if isinstance(body, dict) else None
    if not isinstance(alias, str) or alias not in MODELS:
        log.warning("Rejected unknown model alias; select nemotron or deepseek")
        return error(400, "Select nemotron or deepseek explicitly", "invalid_model")
    # Do not silently discard tools or pretend a parser supports DeepSeek R1.
    if body.get("tools") and body.get("tool_choice") != "none" and not tool_parser(alias):
        return error(400, "Selected model has no validated tool parser; use ordinary chat without tools", "tools_unsupported")
    if busy() or not ready(alias):
        if not busy():
            if warmup_error and warmup_model == alias and time.monotonic() - warmup_failed_at < 60:
                return error(503, "Model startup failed; inspect RunPod logs", "model_start_failed")
            queue_warmup(alias)
        log.info("Model not ready requested=%s warming=%s", alias, warmup_model)
        # Bound waiting below the AnythingLLM SDK timeout; do not cancel shared warmup.
        if warmup_model == alias and warmup_task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(warmup_task), timeout=30)
            except asyncio.TimeoutError:
                return error(503, "Model still loading; retry after Active engine appears in RunPod logs", "model_loading")
            if not ready(alias):
                return error(503, "Model startup failed; inspect RunPod logs", "model_start_failed")
        else:
            return error(503, "Another model is loading; retry after Active engine appears in RunPod logs", "model_loading")
    await lock.acquire()
    client = None
    response = None
    handed_off = False
    try:
        # Recheck after the lock; never restart a different engine inside a chat request.
        if busy() or not ready(alias):
            return error(503, "Model changed; retry", "model_loading")
        which = engine
        payload = dict(body)
        payload["model"] = alias if which == "vllm" else active_checkpoint
        url = "http://127.0.0.1:8000/v1/chat/completions" if which == "vllm" else "http://127.0.0.1:11434/v1/chat/completions"
        client = httpx.AsyncClient(timeout=httpx.Timeout(float(os.getenv("INFERENCE_READ_TIMEOUT", "600")), connect=10), trust_env=False)
        response = await client.send(client.build_request("POST", url, json=payload), stream=True)
        headers = {"X-Inference-Engine": which, "X-Selected-Model": alias}
        if response.status_code >= 400:
            log.warning("Upstream rejected model=%s engine=%s status=%s tools=%s", alias, which, response.status_code, bool(body.get("tools")))
            data = await response.aread()
            if data:
                return Response(data, status_code=response.status_code, media_type="application/json", headers=headers)
            return error(response.status_code, "Inference engine rejected request; inspect RunPod logs", "upstream_error")
        if not body.get("stream"):
            return Response(await response.aread(), media_type="application/json", headers=headers)

        async def stream():
            try:
                async for chunk in response.aiter_bytes():
                    yield chunk
            except (httpx.HTTPError, OSError, asyncio.TimeoutError):
                log.exception("Inference stream interrupted model=%s engine=%s", alias, which)
                import json
                yield ("data: " + json.dumps({"error": {"message": "Inference stream interrupted; inspect RunPod logs", "type": "inference_unavailable", "code": "inference_unavailable"}}) + "\n\n").encode()
                yield b"data: [DONE]\n\n"
            finally:
                try:
                    await response.aclose()
                finally:
                    try:
                        await client.aclose()
                    finally:
                        lock.release()

        handed_off = True
        return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)
    except (httpx.HTTPError, OSError, asyncio.TimeoutError):
        log.exception("Inference connection failed model=%s engine=%s", alias, engine)
        return error(503, "Inference unavailable; inspect logs", "inference_unavailable")
    finally:
        if not handed_off:
            try:
                if response is not None:
                    await response.aclose()
            finally:
                try:
                    if client is not None:
                        await client.aclose()
                finally:
                    lock.release()


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=4000, access_log=False)
