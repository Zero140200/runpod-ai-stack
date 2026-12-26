import asyncio
import json
import threading
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import gateway
from gateway import app, model_config
from fastapi.testclient import TestClient


@contextmanager
def gateway_client(start, preload=False):
    # Install the mock before FastAPI starts its lifespan task. Restore all
    # mutable gateway state so no GPU launches or event loops leak across tests.
    state = dict(lock=asyncio.Lock(), proc=None, engine=None, active_model=None,
                 active_checkpoint=None, warmup_task=None, warmup_model=None,
                 warmup_error=None, warmup_failed_at=0.0, start=start,
                 stop=AsyncMock())
    env = {"PRELOAD_MODEL": str(preload).lower(), "GENERIC_OPEN_AI_MODEL_PREF": "nemotron"}
    with patch.dict("os.environ", env), patch.multiple(gateway, **state):
        with TestClient(app) as client:
            yield client


class GatewayTests(unittest.TestCase):
    def test_engine_defaults(self):
        with patch.dict("os.environ", {}, clear=True):
            for alias in ("nemotron", "deepseek"):
                self.assertEqual(model_config(alias)[0], "vllm")
        with patch.dict("os.environ", {"NEMOTRON_ENGINE": "ollama"}, clear=True):
            self.assertEqual(model_config("nemotron"), ("ollama", "nemotron-3-nano:30b"))

    def test_routes(self):
        with gateway_client(AsyncMock()) as client:
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual({m["id"] for m in client.get("/v1/models").json()["data"]}, {"nemotron", "deepseek"})
            for model in ("litigation", "unknown", None):
                self.assertEqual(client.post("/v1/chat/completions", json={"model": model}).status_code, 400)
            self.assertEqual(client.post("/v1/chat/completions", json={"model":"deepseek","tools":[{}]}).json()["error"]["code"], "tools_unsupported")

    def test_invalid_token_budgets_do_not_start_engine(self):
        start = AsyncMock()
        with gateway_client(start) as client, patch("gateway.context", "8192"):
            for key in ("max_tokens", "max_completion_tokens"):
                for value in (0, -1, 8192, 32768, True, "100", 1.5):
                    with self.subTest(key=key, value=value):
                        response = client.post("/v1/chat/completions", json={"model": "nemotron", key: value})
                        self.assertEqual(response.status_code, 400)
                        self.assertEqual(response.json()["error"]["code"], "invalid_token_limit")
            start.assert_not_awaited()

    def test_malformed_json_does_not_start_engine(self):
        start = AsyncMock()
        with gateway_client(start) as client:
            response = client.post("/v1/chat/completions", content="{", headers={"Content-Type": "application/json"})
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["error"]["code"], "invalid_request")
            start.assert_not_awaited()

    def test_other_model_reports_pending_during_startup_preload(self):
        entered = threading.Event()

        async def block_start(alias):
            entered.set()
            await asyncio.Future()

        start = AsyncMock(side_effect=block_start)
        with gateway_client(start, preload=True) as client:
            self.assertTrue(entered.wait(5), "startup did not schedule preload")
            health = client.get("/health").json()
            self.assertTrue(health["warming_up"])
            self.assertEqual(health["warming_model"], "nemotron")
            response = client.post("/v1/chat/completions", json={"model": "deepseek"})
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json()["error"]["code"], "model_loading")
            start.assert_awaited_once_with("nemotron")

    def test_stack_default_model_supersedes_legacy_preference(self):
        entered = threading.Event()

        async def block_start(alias):
            self.assertEqual(alias, "deepseek")
            entered.set()
            await asyncio.Future()

        start = AsyncMock(side_effect=block_start)
        with patch.dict("os.environ", {"STACK_DEFAULT_MODEL":"deepseek"}):
            with gateway_client(start, preload=True) as client:
                self.assertTrue(entered.wait(5))
                self.assertEqual(client.get("/health").json()["warming_model"], "deepseek")
                start.assert_awaited_once_with("deepseek")

    def test_cold_chat_waits_for_selected_model_and_forwards(self):
        for alias in ("nemotron", "deepseek"):
            with self.subTest(alias=alias):
                async def fake_start(selected):
                    gateway.active_model = selected
                    gateway.engine = "vllm"
                    gateway.proc = SimpleNamespace(returncode=None)

                def upstream(request):
                    self.assertEqual(str(request.url), "http://127.0.0.1:8000/v1/chat/completions")
                    self.assertEqual(json.loads(request.content)["model"], alias)
                    return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

                start = AsyncMock(side_effect=fake_start)
                async_client = httpx.AsyncClient
                with gateway_client(start) as client, patch(
                    "gateway.httpx.AsyncClient",
                    side_effect=lambda **kwargs: async_client(
                        transport=httpx.MockTransport(upstream), **kwargs
                    ),
                ):
                    response = client.post("/v1/chat/completions", json={"model": alias})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers["X-Inference-Engine"], "vllm")
                    self.assertEqual(response.headers["X-Selected-Model"], alias)
                    self.assertEqual(response.json()["choices"][0]["message"]["content"], "ok")
                    start.assert_awaited_once_with(alias)

    def test_failed_warmup_reports_failure_without_restarting(self):
        start = AsyncMock(side_effect=RuntimeError("mock startup failure"))
        with gateway_client(start) as client:
            for _ in range(2):
                response = client.post("/v1/chat/completions", json={"model": "nemotron"})
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["error"]["code"], "model_start_failed")
            self.assertEqual(client.get("/health").json()["warmup_error"], "RuntimeError")
            start.assert_awaited_once_with("nemotron")


class FallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_primary_failure_only_falls_back_to_same_alias(self):
        for alias in gateway.MODELS:
            with patch.dict("os.environ", {"ENABLE_OLLAMA_FALLBACK":"true"}), patch("gateway.stop", new_callable=AsyncMock), patch("gateway.start_engine", new_callable=AsyncMock) as launch:
                launch.side_effect = [RuntimeError("failed"), None]
                await gateway.start(alias)
                self.assertEqual(launch.await_args_list[0].args, (alias, "vllm", gateway.VLLM_CHECKPOINTS[alias]))
                self.assertEqual(launch.await_args_list[1].args, (alias, "ollama", gateway.OLLAMA_CHECKPOINTS[alias]))

    async def test_disabled_fallback(self):
        with patch.dict("os.environ", {"ENABLE_OLLAMA_FALLBACK":"false"}), patch("gateway.stop", new_callable=AsyncMock), patch("gateway.start_engine", new_callable=AsyncMock) as launch:
            launch.side_effect = RuntimeError("failed")
            with self.assertRaises(RuntimeError):
                await gateway.start("nemotron")
            launch.assert_awaited_once()

    async def test_success_does_not_load_other_engine(self):
        with patch("gateway.start_engine", new_callable=AsyncMock) as launch:
            await gateway.start("deepseek")
            launch.assert_awaited_once_with("deepseek", "vllm", gateway.VLLM_CHECKPOINTS["deepseek"])
