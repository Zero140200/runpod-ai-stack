import hashlib
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

RESTORE = Path(__file__).resolve().parents[1] / "scripts" / "restore.sh"


class RestoreTests(unittest.TestCase):
    def run_restore(self, root, name, kind=tarfile.REGTYPE, existing=False, bad_hash=False):
        archive = root / "backup.tar.gz"
        stage = root / "stage"
        with tarfile.open(archive, "w:gz") as tar:
            member = tarfile.TarInfo(name)
            member.type = kind
            if kind == tarfile.REGTYPE:
                member.size = 4
                tar.addfile(member, io.BytesIO(b"test"))
            else:
                member.linkname = "/etc/passwd"
                tar.addfile(member)
        digest = "0" * 64 if bad_hash else hashlib.sha256(archive.read_bytes()).hexdigest()
        Path(str(archive) + ".sha256").write_text(f"{digest}  {archive}\n")
        if existing:
            stage.mkdir()
            (stage / "keep").write_text("original")
        result = subprocess.run(["bash", str(RESTORE), str(archive), str(stage)],
                                env=dict(os.environ, CONFIRM_OFFLINE="yes"),
                                capture_output=True, text=True)
        return result, stage

    def test_restore_preserves_hierarchy(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, stage = self.run_restore(Path(tmp), "workspace/n8n/config")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual((stage / "workspace/n8n/config").read_bytes(), b"test")

    def test_rejects_traversal_and_links(self):
        for name, kind in [("../escape", tarfile.REGTYPE), ("/absolute", tarfile.REGTYPE),
                           ("workspace/link", tarfile.SYMTYPE), ("workspace/link", tarfile.LNKTYPE)]:
            with self.subTest(name=name, kind=kind), tempfile.TemporaryDirectory() as tmp:
                result, stage = self.run_restore(Path(tmp), name, kind)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((Path(tmp) / "escape").exists())

    def test_existing_stage_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, stage = self.run_restore(Path(tmp), "keep", existing=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual((stage / "keep").read_text(), "original")

    def test_checksum_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, stage = self.run_restore(Path(tmp), "workspace/config", bad_hash=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(stage.exists())
