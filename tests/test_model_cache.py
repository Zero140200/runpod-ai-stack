import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from prepare_model import verify, validate_snapshot, safe_relative, copy_ollama_snapshot, mirror_file


class ModelCacheTests(unittest.TestCase):
    def test_verify_rejects_empty_and_wrong_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "data"
            p.write_bytes(b"abc")
            sha256 = hashlib.sha256(b"abc").hexdigest()
            self.assertTrue(verify(p, 3, sha256, "sha256"))
            self.assertTrue(verify(p, 3, hashlib.sha1(b"blob 3\0abc").hexdigest(), "sha1"))
            p.write_bytes(b"xyz")
            self.assertFalse(verify(p, 3, sha256, "sha256"))
            p.write_bytes(b"")
            self.assertFalse(verify(p, 3, sha256, "sha256"))

    def test_model_json_validates_all_and_checks_shards(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "config.json").write_text('{"model_type": "nemotron_h"}')
            (root / "a.safetensors").write_bytes(b"weights")
            (root / "model.safetensors.index.json").write_text('{"weight_map":{"key":"a.safetensors"}}')
            validate_snapshot(root)
            (root / "generation_config.json").write_text("")
            with self.assertRaisesRegex(ValueError, "generation_config.json"):
                validate_snapshot(root)
            (root / "generation_config.json").write_text("{}")
            (root / "a.safetensors").unlink()
            with self.assertRaisesRegex(ValueError, "index.json"):
                validate_snapshot(root)

    def test_mirror_and_safe_path(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = root / "source"
            f.write_bytes(b"abc")
            spec = (3, hashlib.sha256(b"abc").hexdigest(), "sha256")
            mirror_file(f, root / "mirror" / "file", spec)
            self.assertTrue(verify(root / "mirror" / "file", *spec))
            with self.assertRaises(ValueError):
                safe_relative("../escape")

    def test_ollama_only_complete_manifest_published(self):
        with tempfile.TemporaryDirectory() as d:
            src, dst = Path(d) / "src", Path(d) / "dst"
            name = "nemotron-3-nano:30b"
            blobs = src / "blobs"
            blobs.mkdir(parents=True)
            data = b"blob"
            digest = hashlib.sha256(data).hexdigest()
            blob = blobs / ("sha256-" + digest)
            blob.write_bytes(data)
            rel = Path("manifests/registry.ollama.ai/library/nemotron-3-nano/30b")
            (src / rel).parent.mkdir(parents=True)
            desc = {"digest":"sha256:" + digest, "size":len(data)}
            (src / rel).write_text(json.dumps({"schemaVersion":2,"config":desc,"layers":[desc]}))
            self.assertTrue(copy_ollama_snapshot(src, dst, name))
            self.assertTrue((dst / rel).is_file())
            blob.write_bytes(b"wrong")
            self.assertFalse(copy_ollama_snapshot(src, Path(d) / "broken", name))
            self.assertFalse((Path(d) / "broken" / rel).exists())
