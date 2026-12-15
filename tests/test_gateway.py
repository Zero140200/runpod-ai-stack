import unittest
from unittest.mock import AsyncMock, patch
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
    def test_no_fallback(self):
        with TestClient(app) as client:
            with patch("gateway.start", new_callable=AsyncMock) as start:
                start.side_effect = RuntimeError("unavailable")
                for model in ("nemotron", "deepseek"):
                    start.reset_mock()
                    self.assertEqual(client.post("/v1/chat/completions", json={"model": model}).status_code, 503)
                    start.assert_awaited_once_with(model)
