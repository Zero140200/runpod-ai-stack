"""CPU-only control-flow checks; no real database, gateway or user volume."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


STARTUP = Path(__file__).resolve().parents[1] / "scripts" / "start-anythingllm.sh"


class VectorStartupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.storage = root / "storage"
        self.storage.mkdir()
        vectors = root / "qdrant"
        vectors.mkdir()
        self.marker = root / "launched"
        bin_dir = root / "bin"
        bin_dir.mkdir()

        def stub(name, body):
            p = bin_dir / name
            p.write_text("#!/bin/bash\n" + body + "\n")
            p.chmod(0o755)
            return p

        entrypoint = stub("entrypoint", 'touch "$MARKER"')
        stub("curl", 'case "$*" in */v1/models) exit 0;; */collections) exit "${CURL_COLLECTION_RC:-1}";; *) exit 1;; esac')
        stub("stat", 'printf "%s\\n" "${TEST_FS:-nfs}"')
        stub("sleep", "exit 0")
        # Redirect only the application entrypoint in a temporary copy.
        source = STARTUP.read_text()
        self.assertIn("/usr/local/bin/docker-entrypoint.sh", source)
        self.script = root / "start.sh"
        self.script.write_text(source.replace("/usr/local/bin/docker-entrypoint.sh", str(entrypoint)))
        self.env = {
            "PATH": str(bin_dir) + ":" + os.environ["PATH"],
            "STORAGE_DIR": str(self.storage),
            "QDRANT__STORAGE__STORAGE_PATH": str(vectors),
            "MARKER": str(self.marker),
            "VECTOR_DB": "qdrant",
            "QDRANT_MODE": "local",
        }

    def check_start(self, expected, launched, **overrides):
        result = subprocess.run(
            ["bash", str(self.script)], env=self.env | overrides,
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertEqual(self.marker.exists(), launched, result.stdout + result.stderr)
        return result

    def test_nfs_fails_closed(self):
        self.check_start(1, False)

    def test_nfs_recovery_requires_explicit_override(self):
        self.check_start(0, True, STACK_REQUIRE_VECTOR_READY="false")

    def test_compatible_storage_and_ready_endpoint(self):
        self.check_start(0, True, TEST_FS="ext2/ext3", CURL_COLLECTION_RC="0")

    def test_unreachable_external_fails_closed(self):
        self.check_start(1, False, QDRANT_MODE="external")

    def test_unreachable_external_explicit_ui_recovery(self):
        self.check_start(0, True, QDRANT_MODE="external", STACK_REQUIRE_VECTOR_READY="false")

    def test_saved_non_qdrant_backend_is_not_overridden(self):
        settings = self.storage / ".env"
        settings.write_text("VECTOR_DB=lancedb\n")
        self.check_start(0, True)
        self.assertEqual(settings.read_text(), "VECTOR_DB=lancedb\n")
