import importlib.util
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("openwebui_preflight", Path(__file__).resolve().parents[1] / "scripts/openwebui-preflight.py")
preflight = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(preflight)

class OpenWebUIPreflightTest(unittest.TestCase):
    def test_disposable_probe_preserves_source(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)
            original = path / "existing.txt"
            original.write_text("preserve")
            preflight.probe_data_directory(path)
            self.assertEqual(list(path.iterdir()), [original])
            self.assertEqual(original.read_text(), "preserve")

    def test_refuses_bootstrap_without_credentials(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"DATA_DIR": td}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "WEBUI_ADMIN_EMAIL"):
                preflight.main()

    def test_refuses_weak_password(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"DATA_DIR": td, "WEBUI_ADMIN_EMAIL": "smoke@example.invalid", "WEBUI_ADMIN_PASSWORD": "short"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "16 characters"):
                preflight.main()

    def test_existing_local_user_is_readonly(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td)
            dbfile = path / "webui.db"
            with sqlite3.connect(dbfile) as db:
                db.execute('CREATE TABLE "user"(id TEXT)')
                db.execute('INSERT INTO "user" VALUES ("test")')
            before = dbfile.read_bytes()
            with patch.dict(os.environ, {"DATA_DIR": td}, clear=True):
                preflight.main()
            self.assertEqual(before, dbfile.read_bytes())

    def test_external_database_requires_bootstrap_credentials(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"DATA_DIR": td, "DATABASE_URL": "postgresql://example.invalid"}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "WEBUI_ADMIN_EMAIL"):
                preflight.main()

if __name__ == "__main__":
    unittest.main()
