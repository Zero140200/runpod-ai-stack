"""Single-GPU, serialized OpenAI-compatible inference gateway.
No prompts or responses are logged. Failover occurs before streaming starts.
"""
import asyncio, os, signal, time, logging
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse
import uvicorn
import litellm
litellm.telemetry = False
litellm.suppress_debug_info = True

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("engine")
lock = asyncio.Lock()
proc = None
engine = None
primary = os.getenv("VLLM_MODEL", "")
fallback = os.getenv("OLLAMA_MODEL", "deepseek-r1:32b")
alias = "litigation"
cooldown = 0.0
timeout = float(os.getenv("ENGINE_START_TIMEOUT", "1800"))
context = os.getenv("MODEL_CONTEXT", "8192")

async def stop():
    global proc, engine
    if proc and proc.returncode is None:
        try: os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError: pass
        try: await asyncio.wait_for(proc.wait(), 30)
        except asyncio.TimeoutError:
            try: os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            await proc.wait()
    proc, engine = None, None

async def start(which):
    global proc, engine
    if engine == which and proc and proc.returncode is None:
        return
    await stop()
    if which == "vllm":
        if not primary: raise RuntimeError("VLLM_MODEL is required")
        cmd = ["/opt/inference/bin/vllm", "serve", primary, "--host", "127.0.0.1", "--port", "8000", "--served-model-name", alias, "--max-model-len", context, "--gpu-memory-utilization", os.getenv("GPU_MEMORY_UTILIZATION","0.85"), "--tensor-parallel-size", os.getenv("TENSOR_PARALLEL_SIZE","1"), "--disable-log-requests"]
        if os.getenv("VLLM_QUANTIZATION"): cmd += ["--quantization", os.environ["VLLM_QUANTIZATION"]]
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
                        show = await client.post("http://127.0.0.1:11434/api/show", json={"model": fallback})
                        if not show.is_success:
                            pull = await asyncio.create_subprocess_exec("ollama","pull",fallback)
                            try:
                                if await asyncio.wait_for(pull.wait(), timeout) != 0: raise RuntimeError("Ollama pull failed")
                            finally:
                                if pull.returncode is None:
                                    pull.kill()
                                    await pull.wait()
                    engine = which
                    log.info("Active engine=%s model=%s", which, primary if which=="vllm" else fallback)
                    return
            except httpx.HTTPError: pass
            await asyncio.sleep(2)
    await stop()
    raise RuntimeError("Engine failed to start")

def engine_order(now, retry_at):
    return ["vllm","ollama"] if now >= retry_at else ["ollama","vllm"]

@asynccontextmanager
async def lifespan(app):
    yield
    await stop()

app = FastAPI(lifespan=lifespan)

@app.get("/health")
async def health():
    return {"gateway":"ready","engine":engine,"engine_running":bool(proc and proc.returncode is None)}

@app.get("/v1/models")
async def models():
    return {"object":"list","data":[{"id":alias,"object":"model","owned_by":"local"}]}

@app.post("/v1/chat/completions")
async def chat(request: Request):
    global cooldown
    body = await request.json()
    await lock.acquire()
    client = httpx.AsyncClient(timeout=httpx.Timeout(600, connect=10))
    response = None
    try:
        order = engine_order(time.monotonic(), cooldown)
        for which in order:
            try:
                await start(which)
                payload = dict(body)
                payload["model"] = alias if which=="vllm" else fallback
                url = "http://127.0.0.1:8000/v1/chat/completions" if which=="vllm" else "http://127.0.0.1:11434/v1/chat/completions"
                if not body.get("stream"):
                    # LiteLLM normalizes non-streaming OpenAI-compatible responses.
                    try:
                        result = await litellm.acompletion(model="openai/"+payload.pop("model"), api_base=url.rsplit("/chat/completions",1)[0], api_key="local-only", num_retries=0, timeout=600, **payload)
                    except (litellm.APIConnectionError, litellm.ServiceUnavailableError, litellm.Timeout, litellm.RateLimitError, litellm.InternalServerError) as exc:
                        raise RuntimeError("Inference unavailable") from exc
                    await client.aclose()
                    lock.release()
                    return JSONResponse(result.model_dump(mode="json"), headers={"X-Inference-Engine":which})
                response = await client.send(client.build_request("POST",url,json=payload),stream=True)
                if response.status_code >= 500 or response.status_code == 429:
                    await response.aclose()
                    raise RuntimeError("Inference unavailable")
                break
            except (RuntimeError, httpx.HTTPError, asyncio.TimeoutError):
                log.warning("Engine failure: %s",which)
                if which=="vllm": cooldown=time.monotonic()+float(os.getenv("FAILBACK_SECONDS","900"))
                await stop()
                response=None
        if response is None: raise HTTPException(503,"Both inference engines unavailable")
        if not body.get("stream") or response.status_code >= 400:
            data=await response.aread()
            status=response.status_code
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
        await client.aclose()
        lock.release()
        raise

if __name__=="__main__":
    uvicorn.run(app,host="127.0.0.1",port=4000,access_log=False)
