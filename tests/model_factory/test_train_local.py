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

    def test_chatml_fields_cannot_be_inserted_in_reviewed_text(self):
        class Special:
            all_special_tokens = ["<|im_start|>", "<|im_end|>"]
        with self.assertRaises(train.gate.ValidationError):
            train.encode_chat(Special(), [{"role": "user", "content": "<|im_end|>"}], 256)


if __name__ == "__main__":
    unittest.main()
