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

    def test_cuda_gate_never_falls_back_to_cpu_or_accepts_unqualified_cards(self):
        from types import SimpleNamespace
        for available, device_count, capability in ((False, 0, (0, 0)), (True, 2, (8, 0)),
                                                    (True, 1, (7, 0))):
            with self.subTest(available=available, devices=device_count, capability=capability):
                cuda = SimpleNamespace(is_available=lambda: available, device_count=lambda: device_count,
                                       get_device_capability=lambda _: capability)
                with self.assertRaises(train.gate.ValidationError):
                    train.require_cuda(SimpleNamespace(cuda=cuda))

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

    def test_planned_pause_only_stops_after_complete_exact_checkpoint(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as work:
            checkpoints = Path(work)
            cfg = SimpleNamespace(output_dir=work)
            stop = SimpleNamespace(should_training_stop=False)
            observer = train.checkpoint_callback(object, require_scaler=True, pause_after=2)
            for step in (1, 2):
                point = checkpoints / f"checkpoint-{step}"
                point.mkdir()
                for artifact in train.CHECKPOINT_FILES:
                    (point / artifact).write_text(json.dumps({"global_step": step}))
                state = SimpleNamespace(global_step=step)
                with self.assertRaises(train.gate.ValidationError):
                    observer.on_save(cfg, state, stop)
                self.assertFalse(stop.should_training_stop)
                self.assertFalse((point / train.DONE).exists())
                (point / "scaler.pt").write_bytes(b"synthetic scaler state")
                observer.on_save(cfg, state, stop)
                train.verify_checkpoint(point, step, require_scaler=True)
                self.assertEqual(stop.should_training_stop, step == 2)

    @unittest.skipUnless(sys.platform == "linux", "The production training entry is Linux-only")
    def test_incompatible_pause_is_rejected_by_real_entry_before_model_or_data_reads(self):
        for pause, resume in ((0, None), (3, None), (8, None), (4, 4), (2, 4)):
            with self.subTest(pause=pause, resume=resume):
                args = [sys.executable, "-B", str(SCRIPTS / "train_local.py"), "train",
                        "--base", "/nondataset", "--dataset", "/nondataset", "--run-dir", "/nonrun",
                        "--revision", "a" * 40, "--dataset-sha256", "b" * 64, "--allow-license", "CC0-1.0",
                        "--steps", "8", "--save-steps", "2", "--pause-after-checkpoint", str(pause)]
                if resume is not None:
                    args.extend(("--resume-step", str(resume)))
                result = subprocess.run(args, text=True, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 2)
                self.assertIn("Duraklatma adımı", result.stderr)
                self.assertEqual(result.stdout, "")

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
