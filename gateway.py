"""Single-GPU, serialized OpenAI-compatible inference gateway.
No prompts or responses are logged. Requests never fail over to another model.
"""
import asyncio, os, signal, time, logging
from contextlib import asynccontextmanager
import json
from pathlib import Path
import httpx
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse
import uvicorn

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("engine")
lock = asyncio.Lock()
proc = None
engine = None
VLLM_CHECKPOINTS = {
    "nemotron": "stelterlab/NVIDIA-Nemotron-3-Nano-30B-A3B-AWQ",
    "deepseek": "ai-and-society/DeepSeek-R1-Distill-Qwen-32B-awq",
}
OLLAMA_CHECKPOINTS = {"nemotron": "nemotron-3-nano:30b", "deepseek": "deepseek-r1:32b"}

def model_config(alias):
    prefix = alias.upper()
    which = os.getenv(prefix + "_ENGINE", "vllm")
    defaults = VLLM_CHECKPOINTS if which == "vllm" else OLLAMA_CHECKPOINTS
    return which, os.getenv(prefix + "_MODEL", defaults[alias])

MODELS = {alias: model_config(alias) for alias in VLLM_CHECKPOINTS}
active_model = None
warmup_task = None
warmup_error = None
timeout = float(os.getenv("ENGINE_START_TIMEOUT", "1800"))
context = os.getenv("MODEL_CONTEXT", "8192")

async def stop():
    global proc, engine, active_model
    if proc and proc.returncode is None:
        try: os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError: pass
        try: await asyncio.wait_for(proc.wait(), 30)
        except asyncio.TimeoutError:
            try: os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            await proc.wait()
    proc, engine, active_model = None, None, None

def validate_checkpoint(checkpoint):
    """Repair only the config file; preserve weights and workspace data."""
    local = Path(checkpoint)
    def validate(path):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict) or not data.get("model_type"):
            raise ValueError("Missing model_type in model configuration")
    if local.is_dir():
        validate(local / "config.json")
        return
    from huggingface_hub import hf_hub_download
    path = hf_hub_download(checkpoint, "config.json")
    try:
        validate(path)
    except (ValueError, OSError):
        log.warning("Invalid cached model configuration; downloading replacement")
        path = hf_hub_download(checkpoint, "config.json", force_download=True)
        validate(path)

async def start(alias):
    global proc, engine, active_model
    which, checkpoint = MODELS[alias]
    if which not in ("vllm", "ollama") or not checkpoint:
        raise RuntimeError("Invalid model configuration")
    if active_model == alias and engine == which and proc and proc.returncode is None:
        return
    await stop()
    if which == "vllm":
        try:
            await asyncio.wait_for(asyncio.to_thread(validate_checkpoint, checkpoint), timeout)
        except Exception as exc:
            log.exception("Model configuration validation failed for %s", alias)
            raise RuntimeError("Model configuration validation failed") from exc
        cmd = ["/opt/inference/bin/vllm", "serve", checkpoint, "--host", "127.0.0.1", "--port", "8000", "--served-model-name", alias, "--max-model-len", context, "--gpu-memory-utilization", os.getenv("GPU_MEMORY_UTILIZATION","0.85"), "--tensor-parallel-size", os.getenv("TENSOR_PARALLEL_SIZE","1"), "--disable-log-requests"]
        quant = os.getenv(alias.upper() + "_QUANTIZATION")
        if quant: cmd += ["--quantization", quant]
        parser = os.getenv(alias.upper() + "_TOOL_CALL_PARSER", "qwen3_coder" if alias == "nemotron" else "")
        if parser:
            cmd += ["--enable-auto-tool-choice", "--tool-call-parser", parser]
        reasoning = os.getenv(alias.upper() + "_REASONING_PARSER", "deepseek_r1" if alias == "deepseek" else "nemotron_v3")
        if reasoning: cmd += ["--reasoning-parser", reasoning]
        cmd += ["--max-num-seqs", "1", "--enforce-eager"]
        url = "http://127.0.0.1:8000/health"
    else:
        cmd = ["ollama", "serve"]
        url = "http://127.0.0.1:11434/api/tags"
    proc = await asyncio.create_subprocess_exec(*cmd, start_new_session=True)
    deadline = time.monotonic() + timeout
    async with httpx.AsyncClient(timeout=5) as client:
        while time.monotonic() < deadline:
            if proc.returncode is not None: break
            try:
                if (await client.get(url)).is_success:
                    if which == "ollama":
                        show = await client.post("http://127.0.0.1:11434/api/show", json={"model": checkpoint})
                        if not show.is_success:
                            pull = await asyncio.create_subprocess_exec("ollama","pull",checkpoint)
                            try:
                                if await asyncio.wait_for(pull.wait(), timeout) != 0: raise RuntimeError("Ollama pull failed")
                            finally:
                                if pull.returncode is None:
                                    pull.kill()
                                    await pull.wait()
                    engine = which
                    active_model = alias
                    log.info("Active engine=%s model=%s", which, alias)
                    return
            except httpx.HTTPError: pass
            await asyncio.sleep(2)
    exit_code = proc.returncode if proc else None
    log.error("Engine startup failed: model=%s engine=%s exit_code=%s", alias, which, exit_code)
    await stop()
    raise RuntimeError("Engine failed to start")

@asynccontextmanager
async def lifespan(app):
    yield
    if warmup_task and not warmup_task.done():
        warmup_task.cancel()
        await asyncio.gather(warmup_task, return_exceptions=True)
    await stop()

app = FastAPI(lifespan=lifespan)

@app.get("/health")
async def health():
    return {"gateway":"ready","engine":engine,"model":active_model,"engine_running":bool(proc and proc.returncode is None),"warming_up":bool(warmup_task and not warmup_task.done()),"warmup_error":warmup_error}

async def warmup(alias):
    global warmup_error
    async with lock:
        try:
            await start(alias)
        except Exception as exc:
            warmup_error = type(exc).__name__
            log.exception("Model warmup failed")
            await stop()

@app.post("/warmup/{alias}")
async def request_warmup(alias: str):
    global warmup_task, warmup_error
    if alias not in MODELS:
        raise HTTPException(400, "Unknown model")
    if warmup_task and not warmup_task.done():
        raise HTTPException(409, "Warmup already running")
    warmup_error = None
    warmup_task = asyncio.create_task(warmup(alias))
    return JSONResponse({"requested": alias, "status": "loading"}, status_code=202)

@app.get("/v1/models")
async def models():
    return {"object":"list","data":[{"id":alias,"object":"model","owned_by":"local"} for alias in MODELS]}

@app.post("/v1/chat/completions")
async def chat(request: Request):
    body = await request.json()
    alias = body.get("model")
    if not isinstance(alias, str) or alias not in MODELS:
        raise HTTPException(400, "Select nemotron or deepseek explicitly")
    which, _ = MODELS[alias]
    if which == "vllm" and body.get("tools") and body.get("tool_choice") != "none" and not os.getenv(alias.upper() + "_TOOL_CALL_PARSER", "qwen3_coder" if alias == "nemotron" else ""):
        log.warning("Tool request rejected: model=%s has no configured tool parser; use ordinary chat", alias)
        return JSONResponse({"error":{"message":"Selected model has no validated tool parser. Use ordinary chat without @agent, or select a tool-capable model.","type":"invalid_request_error"}}, status_code=400)
    if active_model != alias or not proc or proc.returncode is not None:
        global warmup_task, warmup_error
        if not warmup_task or warmup_task.done():
            warmup_error = None
            warmup_task = asyncio.create_task(warmup(alias))
        log.info("Model not ready: requested=%s; retry after warmup completes", alias)
        return JSONResponse({"error":{"message":"Model is warming up. Check RunPod logs for Active engine and retry.","type":"model_loading"}}, status_code=503)
    await lock.acquire()
    client = httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10))
    response = None
    try:
        which, checkpoint = MODELS[alias]
        try:
            await start(alias)
            payload = dict(body)
            payload["model"] = alias if which == "vllm" else checkpoint
            url = "http://127.0.0.1:8000/v1/chat/completions" if which == "vllm" else "http://127.0.0.1:11434/v1/chat/completions"
            response = await client.send(client.build_request("POST", url, json=payload), stream=True)
        except (RuntimeError, httpx.HTTPError, asyncio.TimeoutError, OSError):
            log.exception("Inference unavailable for model=%s", alias)
            await stop()
            raise HTTPException(503, "Selected model unavailable; no substitution performed")
        if not body.get("stream") or response.status_code >= 400:
            data=await response.aread()
            status=response.status_code
            if status >= 400:
                log.warning("Upstream rejected request: model=%s engine=%s status=%s tools=%s stream=%s", alias, which, status, bool(body.get("tools")), bool(body.get("stream")))
            await response.aclose()
            await client.aclose()
            lock.release()
            from fastapi.responses import Response
            return Response(data,status_code=status,media_type="application/json",headers={"X-Inference-Engine":engine or "unknown"})
        async def stream():
            try:
                async for chunk in response.aiter_bytes(): yield chunk
            finally:
                await response.aclose()
                await client.aclose()
                lock.release()
        return StreamingResponse(stream(),media_type="text/event-stream",headers={"X-Inference-Engine":engine or "unknown"})
    except BaseException:
        if response is not None:
            await response.aclose()
        await client.aclose()
        lock.release()
        raise

if __name__=="__main__":
    uvicorn.run(app,host="127.0.0.1",port=4000,access_log=False)
