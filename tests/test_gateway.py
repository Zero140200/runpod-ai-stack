import unittest
from unittest.mock import AsyncMock, patch
import gateway
from gateway import app, model_config
from fastapi.testclient import TestClient


class GatewayTests(unittest.TestCase):
    def test_engine_defaults(self):
        with patch.dict("os.environ", {}, clear=True):
            for alias in ("nemotron", "deepseek"):
                self.assertEqual(model_config(alias)[0], "vllm")
        with patch.dict("os.environ", {"NEMOTRON_ENGINE": "ollama"}, clear=True):
            self.assertEqual(model_config("nemotron"), ("ollama", "nemotron-3-nano:30b"))

    def test_routes(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual({m["id"] for m in client.get("/v1/models").json()["data"]}, {"nemotron", "deepseek"})
            for model in ("litigation", "unknown", None):
                self.assertEqual(client.post("/v1/chat/completions", json={"model": model}).status_code, 400)
            self.assertEqual(client.post("/v1/chat/completions", json={"model":"deepseek","tools":[{}]}).json()["error"]["code"], "tools_unsupported")

    def test_loading_returns_promptly(self):
        with TestClient(app) as client:
            with patch("gateway.start", new_callable=AsyncMock) as start:
                response = client.post("/v1/chat/completions", json={"model":"nemotron"})
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["error"]["code"], "model_loading")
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
