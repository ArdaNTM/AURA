"""Private operator CLI reads only the bounded projection of trainer metrics."""
from pathlib import Path
from types import SimpleNamespace
import json
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "model_factory"
sys.path.insert(0, str(SCRIPTS))
import train_local as prod
sys.path.remove(str(SCRIPTS))


@unittest.skipUnless(sys.platform == "linux", "Private Linux run metadata")
class TrainingProgressTest(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.run = Path(work.name)

    def cli(self):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "train_local.py"), "progress",
                               "--run-dir", str(self.run)], capture_output=True, text=True, timeout=5)

    def test_running_then_rollback_start_and_completion(self):
        cuda = SimpleNamespace(max_memory_allocated=lambda _: 24000, max_memory_reserved=lambda _: 72000)
        first = prod.TrainingProgress(self.run, 2, 0, cuda)
        callback = first.callback(object)
        with first.track():
            self.assertEqual(json.loads(self.cli().stdout)["step"], 0)
            callback.on_step_end(None, SimpleNamespace(global_step=1), None)
            callback.on_log(None, None, None, {"loss": 1.23456789, "dataset": "PRIVATE_LITERAL"})
            sample = self.cli()
            self.assertEqual(sample.returncode, 0, sample.stderr)
            self.assertNotIn("PRIVATE_LITERAL", sample.stdout)
            self.assertEqual(json.loads(sample.stdout)["loss"], 1.234568)
        resumed = prod.TrainingProgress(self.run, 2, 1)
        callback = resumed.callback(object)
        with resumed.track():
            callback.on_step_end(None, SimpleNamespace(global_step=2), None)
            callback.on_log(None, None, None, {"loss": float("inf"), "eval_loss": 0.435})
            sample = resumed.record("adapter_saved")
        self.assertEqual(json.loads(self.cli().stdout), sample)
        self.assertEqual((sample["resumed_from"], sample["step"]), (1, 2))
        self.assertEqual(sample["status"], "adapter_saved")
        self.assertIsNone(sample["peak_cuda_allocated_bytes"])
        self.assertIsNone(sample["loss"])
        self.assertEqual(sample["eval_loss"], 0.435)
        self.assertEqual((self.run / prod.PROGRESS).stat().st_mode & 0o777, 0o600)

    def test_interrupt_and_oom_do_not_report_model_or_raw_exception(self):
        for exc, category in ((KeyboardInterrupt, "interrupted"), (RuntimeError, "failed"),
                              (type("OutOfMemoryError", (RuntimeError,), {}), "cuda_oom")):
            progress = prod.TrainingProgress(self.run, 2, 0)
            with self.assertRaises(exc):
                with progress.track():
                    raise exc("PRIVATE_LITERAL")
            sample = self.cli()
            self.assertEqual(sample.returncode, 0, sample.stderr)
            self.assertEqual(json.loads(sample.stdout)["status"], category)
            self.assertNotIn("PRIVATE_LITERAL", sample.stdout + sample.stderr)

    def test_malformed_or_redirected_report_is_not_disclosed(self):
        progress = prod.TrainingProgress(self.run, 8, 2)
        payload = progress.record("running")
        path = self.run / prod.PROGRESS
        data = self.run / "outside"
        path.rename(data)
        path.symlink_to(data)
        self.assertEqual(self.cli().returncode, 2)
        path.unlink()
        data.rename(path)
        path.write_text(json.dumps({**payload, "private_text": "PRIVATE_LITERAL"}))
        rejected = self.cli()
        self.assertEqual(rejected.returncode, 2)
        self.assertEqual(rejected.stdout, "")
        self.assertNotIn("PRIVATE_LITERAL", rejected.stderr)
