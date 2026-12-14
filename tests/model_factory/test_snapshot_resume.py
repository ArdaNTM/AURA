"""Linux recovery behavior; no CI downloads or accelerator requirements."""
import json
from pathlib import Path
import select
import signal
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "model_factory"
sys.path.insert(0, str(SCRIPTS))
import train_local as train
sys.path.remove(str(SCRIPTS))

REVISION = "1" * 40


def complete(download):
    for name in ("config.json", "tokenizer.json", "tokenizer_config.json"):
        (download / name).write_text('{"model_type":"qwen3"}', encoding="utf-8")
    (download / "model.safetensors").write_bytes(b"fixture bytes")
    (download / "LICENSE").write_text("fixture license", encoding="utf-8")


@unittest.skipUnless(sys.platform == "linux", "Model Factory snapshot requires Linux")
class SnapshotResume(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.models = Path(temp.name) / "models"
        self.args = SimpleNamespace(models_dir=self.models, revision=REVISION)
        self.stage = self.models / (".aura-download-" + REVISION)
        self.dest = self.models / REVISION

    def snapshot_with(self, function):
        with patch.dict(sys.modules, {"huggingface_hub": SimpleNamespace(snapshot_download=function)}):
            return train.snapshot(self.args)

    def test_disconnect_preserves_cache_then_publishes_without_redisclosure_or_copy(self):
        def broken(**kwargs):
            self.assertEqual(kwargs["endpoint"], "https://huggingface.co")
            self.assertEqual(kwargs["repo_id"], train.MODEL_ID)
            self.assertEqual(kwargs["revision"], REVISION)
            self.assertFalse(kwargs["token"])
            scratch = kwargs["local_dir"] / ".cache"
            scratch.mkdir()
            (scratch / "unfinished").write_bytes(b"retained partial")
            complete(kwargs["local_dir"])
            raise ConnectionError
        with self.assertRaises(ConnectionError):
            self.snapshot_with(broken)
        self.assertFalse(self.dest.exists())
        inode = (self.stage / "download/model.safetensors").stat().st_ino

        def finish(**kwargs):
            self.assertEqual((kwargs["local_dir"] / ".cache/unfinished").read_bytes(), b"retained partial")
        report = self.snapshot_with(finish)
        self.assertTrue(report["reused_download_area"])
        self.assertEqual((self.dest / "model.safetensors").stat().st_ino, inode)
        self.assertFalse(self.stage.exists())
        self.assertFalse((self.dest / ".cache").exists())
        self.assertEqual(train.read_json(self.dest / train.SOURCE), train.source(REVISION))
        with self.assertRaisesRegex(train.gate.ValidationError, "üzerine yazılmadı"):
            self.snapshot_with(lambda **kw: self.fail("existing model must not trigger network"))

    def test_process_death_releases_only_lock_and_preserves_partial(self):
        worker = """
import sys, time
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import train_local as train

def hung(**kwargs):
    (kwargs['local_dir'] / 'config.json').write_text('token marker')
    print('started', flush=True)
    time.sleep(120)

sys.modules['huggingface_hub'] = SimpleNamespace(snapshot_download=hung)
train.snapshot(SimpleNamespace(models_dir=Path(sys.argv[2]), revision=sys.argv[3]))
"""
        with subprocess.Popen([sys.executable, "-B", "-c", worker, str(SCRIPTS), str(self.models), REVISION],
                              stdout=subprocess.PIPE) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                self.assertEqual(proc.stdout.readline(), b"started\n")
                with self.assertRaisesRegex(train.gate.ValidationError, "meşgul"):
                    self.snapshot_with(lambda **kw: self.fail("second downloader reached Hub"))
            finally:
                proc.kill()
                self.assertEqual(proc.wait(5), -signal.SIGKILL)
        self.assertFalse(self.dest.exists())

        def finish(**kwargs):
            self.assertEqual((kwargs["local_dir"] / "config.json").read_text(), "token marker")
            complete(kwargs["local_dir"])
        self.assertTrue(self.snapshot_with(finish)["reused_download_area"])

    def test_mismatched_resume_identity_or_symlink_never_reaches_downloader(self):
        (self.stage / "download").mkdir(mode=0o700, parents=True)
        self.stage.chmod(0o700)
        self.models.chmod(0o700)
        (self.stage / train.SOURCE).write_text("{}")
        with self.assertRaisesRegex(train.gate.ValidationError, "kimliği eşleşmiyor"):
            self.snapshot_with(lambda **kw: self.fail("foreign area was adopted"))
        (self.stage / train.SOURCE).write_text(json.dumps(train.source(REVISION)))
        (self.stage / "download/config.json").symlink_to(self.models / "not-the-model")
        with self.assertRaisesRegex(train.gate.ValidationError, "bağlantı"):
            self.snapshot_with(lambda **kw: self.fail("linked area was adopted"))

    def test_publication_requires_exact_pinned_lfs_bytes_even_if_artifact_has_same_size(self):
        self.args.revision = train.PRODUCTION_REVISION
        def damaged(**kwargs):
            complete(kwargs["local_dir"])
            (kwargs["local_dir"] / "model.safetensors").write_bytes(b"reject")
        with patch.object(train, "PRODUCTION_LFS", {"model.safetensors": (6, "0" * 64)}):
            with self.assertRaisesRegex(train.gate.ValidationError, "SHA-256"):
                self.snapshot_with(damaged)
        self.assertFalse((self.models / train.PRODUCTION_REVISION).exists())

    def test_external_destination_race_cannot_replace_existing_directory(self):
        def competing_writer(**kwargs):
            complete(kwargs["local_dir"])
            self.dest.mkdir()
            self.inode = self.dest.stat().st_ino
        with self.assertRaises(FileExistsError):
            self.snapshot_with(competing_writer)
        self.assertEqual(self.dest.stat().st_ino, self.inode)
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertTrue((self.stage / "download/model.safetensors").exists())
