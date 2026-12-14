import unittest
from gateway import engine_order, app
from fastapi.testclient import TestClient

class GatewayTests(unittest.TestCase):
    def test_order(self):
        self.assertEqual(engine_order(0, 1), ["ollama", "vllm"])
        self.assertEqual(engine_order(1, 1), ["vllm", "ollama"])
    def test_routes(self):
        with TestClient(app) as client:
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/v1/models").json()["data"][0]["id"], "litigation")
