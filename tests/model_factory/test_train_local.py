import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "model_factory"
sys.path.insert(0, str(SCRIPTS))
import train_local as train
sys.path.remove(str(SCRIPTS))


class TrainingContract(unittest.TestCase):
    def test_revision_and_off_wsl_entrypoint_fail_before_writes(self):
        ans = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "train_local.py"), "snapshot",
             "--models-dir", "/nonexistent", "--revision", "main"],
            capture_output=True, timeout=5,
        )
        self.assertEqual(ans.returncode, 2)
        self.assertNotIn(b"model_snapshot_ready", ans.stdout)

    def test_checkpoint_must_complete_and_match_exact_step(self):
        with tempfile.TemporaryDirectory() as scratch:
            p = Path(scratch) / "checkpoint-2"
            p.mkdir()
            for artifact in train.CHECKPOINT_FILES:
                (p / artifact).write_text(json.dumps({"global_step": 2}))
            with self.assertRaises(train.gate.ValidationError):
                train.verify_checkpoint(p, 2)
            (p / train.DONE).write_text('{"step": 2}')
            train.verify_checkpoint(p, 2)
            with self.assertRaises(train.gate.ValidationError):
                train.verify_checkpoint(p, 3)

    @unittest.skipUnless(sys.platform == "linux", "Linux run lock")
    def test_lock_excludes_second_process_but_releases_after_kill(self):
        with tempfile.TemporaryDirectory() as scratch:
            code = ("import sys,time; from pathlib import Path;"
                    f"sys.path.insert(0,{str(SCRIPTS)!r});"
                    "import train_local as t\n"
                    "with t.run_lock(Path(sys.argv[1])):\n"
                    " print('LOCKED',flush=True)\n time.sleep(30)\n")
            process = subprocess.Popen([sys.executable, "-B", "-c", code, scratch],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self.assertEqual(process.stdout.readline().strip(), "LOCKED")
                with self.assertRaises(train.gate.ValidationError):
                    with train.run_lock(Path(scratch)):
                        self.fail("concurrent lock acquired")
            finally:
                process.kill()
                process.communicate(timeout=5)
            self.assertTrue((Path(scratch) / ".training.lock").is_file())
            with train.run_lock(Path(scratch)):
                pass

    def test_fp16_resume_requires_scaler_state(self):
        with tempfile.TemporaryDirectory() as scratch:
            p = Path(scratch) / "checkpoint-1"
            p.mkdir()
            for artifact in train.CHECKPOINT_FILES:
                (p / artifact).write_text('{"global_step": 1}')
            (p / train.DONE).write_text('{"step": 1}')
            with self.assertRaises(train.gate.ValidationError):
                train.verify_checkpoint(p, 1, require_scaler=True)
            (p / "scaler.pt").write_bytes(b"synthetic scaler state")
            train.verify_checkpoint(p, 1, require_scaler=True)

    def test_chatml_fields_cannot_be_inserted_in_reviewed_text(self):
        class Special:
            all_special_tokens = ["<|im_start|>", "<|im_end|>"]
        with self.assertRaises(train.gate.ValidationError):
            train.encode_chat(Special(), [{"role": "user", "content": "<|im_end|>"}], 256)


if __name__ == "__main__":
    unittest.main()
