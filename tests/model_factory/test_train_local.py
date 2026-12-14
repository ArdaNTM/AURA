import hashlib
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

    @unittest.skipUnless(sys.platform == "linux", "Linux training lease")
    def test_read_only_resume_plan_binds_latest_private_checkpoint(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            checkpoints = run / "checkpoints"
            checkpoints.mkdir(mode=0o700)
            cp = checkpoints / "checkpoint-5"
            cp.mkdir(mode=0o700)
            receipt = run / train.RUN
            train.write_json(receipt, {**train.source(train.PRODUCTION_REVISION),
                "dataset_sha256": "a" * 64, "licenses": ["MIT"],
                "max_length": 512, "max_steps": 10, "save_steps": 5, "accumulate": 4,
                "seed": 42, "precision": "fp16", "profile": "qlora-nf4-r8-v1"})
            args = SimpleNamespace(run_dir=run, resume_step=5, dataset_sha256="a"*64,
                                   revision=train.PRODUCTION_REVISION,
                                   run_identity_sha256=hashlib.sha256(receipt.read_bytes()).hexdigest())
            for name in train.CHECKPOINT_FILES:
                (cp / name).write_text('{"global_step": 5}')
            (cp / train.DONE).write_text('{"step": 5}')
            with train.run_lock(run):
                with self.assertRaises(train.gate.ValidationError):
                    train.plan_resume(args)
            with self.assertRaises(train.gate.ValidationError):
                train.plan_resume(args)  # No FP16 scaler.
            (cp / "scaler.pt").write_bytes(b"never unpickled")
            existing = sorted(run.rglob("*"))
            plan = train.plan_resume(args)
            self.assertEqual(plan["status"], "checkpoint_resume_plan_only")
            self.assertIn("--resume-step", plan["train_arguments"])
            self.assertRegex(plan["checkpoint_sha256"], r"^[a-f0-9]{64}$")
            self.assertEqual(plan["train_arguments"][4:6], ["--checkpoint-sha256", plan["checkpoint_sha256"]])
            args.checkpoint_sha256 = plan["checkpoint_sha256"]
            self.assertEqual(train.plan_resume(args), plan)
            (cp / "scaler.pt").write_bytes(b"tampered bytes")
            with self.assertRaisesRegex(train.gate.ValidationError, "Checkpoint baytları"):
                train.plan_resume(args)
            (cp / "scaler.pt").write_bytes(b"never unpickled")
            self.assertNotIn(str(run), json.dumps(plan))
            self.assertEqual(existing, sorted(run.rglob("*")))
            (checkpoints / "checkpoint-10").mkdir()  # Incomplete later checkpoint.
            with self.assertRaises(train.gate.ValidationError):
                train.plan_resume(args)
            (checkpoints / "checkpoint-10").rmdir()
            self.assertNotIn("--allow-language", plan["train_arguments"])
            legacy_receipt = receipt.read_bytes()
            legacy_sha = args.run_identity_sha256
            multilingual = {**json.loads(legacy_receipt), **train.gate.language_receipt(["tr","en"])}
            receipt.write_text(json.dumps(multilingual))
            args.run_identity_sha256 = hashlib.sha256(receipt.read_bytes()).hexdigest()
            with self.assertRaisesRegex(train.gate.ValidationError, "Checkpoint baytları"):
                train.plan_resume(args)
            args.checkpoint_sha256 = None
            multi_plan = train.plan_resume(args)
            self.assertEqual(multi_plan["train_arguments"][-4:],
                             ["--allow-language", "en", "--allow-language", "tr"])
            self.assertNotEqual(multi_plan["checkpoint_sha256"], plan["checkpoint_sha256"])
            multilingual["languages"] = ["en", "en", "tr"]
            receipt.write_text(json.dumps(multilingual))
            args.run_identity_sha256 = hashlib.sha256(receipt.read_bytes()).hexdigest()
            with self.assertRaisesRegex(train.gate.ValidationError, "kanonik"):
                train.plan_resume(args)
            receipt.write_bytes(legacy_receipt)
            args.run_identity_sha256 = legacy_sha
            args.checkpoint_sha256 = plan["checkpoint_sha256"]
            receipt.write_bytes(receipt.read_bytes() + b" ")
            with self.assertRaises(train.gate.ValidationError):
                train.plan_resume(args)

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

    @unittest.skipUnless(sys.platform == "linux", "Linux GPU lease")
    def test_model_factory_and_inference_share_actual_gpu_lease_at_cli(self):
        from unittest.mock import patch
        with patch.object(sys, "path", [str(SCRIPTS.parent), *sys.path]):
            from local_gpu_exchange import worker_lease
            from local_gpu_handoff import directory as open_directory
        with tempfile.TemporaryDirectory() as scratch:
            owner = Path(scratch)
            shared, run, worker = owner / "gpu", owner / "run", owner / "worker"
            shared.mkdir(mode=0o700)
            worker.mkdir(mode=0o700)
            train_entry = [sys.executable, "-B", str(SCRIPTS / "train_local.py")]
            common = ["--gpu-lease-dir", shared]
            train_args = ["train", "--base", owner / "no-model", "--dataset", owner / "no-dataset",
                          "--run-dir", run, "--revision", "a" * 40, "--dataset-sha256", "b" * 64,
                          "--allow-license", "CC0-1.0", *common]
            token = owner / "channel-key"
            token.write_text("aura-gpu-" + "x" * 43)
            token.chmod(0o600)
            before = shared.stat()
            with open_directory(worker) as fd:
                with worker_lease(shared, fd):
                    for command in (train_args, ["cuda-smoke", *common],
                                    ["cuda-fit", "--base", owner / "no-model", "--revision", "a" * 40,
                                     "--max-length", "128", *common]):
                        blocked = subprocess.run([*train_entry, *command], capture_output=True, timeout=5)
                        self.assertEqual(blocked.returncode, 2, blocked.stderr)
                        self.assertEqual(blocked.stdout, b"")
                        self.assertIn("CUDA işlemi başlatılmadı".encode(), blocked.stderr)
                        self.assertFalse(run.exists())
                with train.gpu_lease(shared):
                    denied = subprocess.run(
                        [sys.executable, "-IB", str(SCRIPTS.parent / "local_gpu_exchange.py"), "pull",
                         "--directory", worker, "--channel-key-file", token, "--channel-port", "19494",
                         "--model", "aura-qwen:q4", "--model-sha256", "a" * 64,
                         "--request-sha256", "b" * 64, "--server-cert-sha256", "c" * 64,
                         "--trust-ca", owner / "no-ca", *common], capture_output=True, timeout=5,
                    )
                    self.assertEqual(denied.returncode, 2, denied.stderr)
                    self.assertEqual(denied.stdout, b"")
                    self.assertIn("Yerel GPU kira dizini meşgul; iş başlatılmadı.".encode(), denied.stderr)
                    self.assertEqual(list(worker.iterdir()), [])
                with worker_lease(shared, fd):
                    pass
            self.assertEqual(list(shared.iterdir()), [])
            self.assertEqual(shared.stat().st_ino, before.st_ino)

    @unittest.skipUnless(sys.platform == "linux", "Linux GPU lease")
    def test_gpu_lease_rejects_directory_aliases_bad_modes_and_pin_abbreviation(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            parent = root / "real"
            parent.mkdir(mode=0o700)
            actual = parent / "gpu"
            actual.mkdir(mode=0o700)
            (root / "alias").symlink_to(parent, target_is_directory=True)
            (root / "direct").symlink_to(actual, target_is_directory=True)
            exposed = root / "public"
            exposed.mkdir(mode=0o755)
            for path in (root / "alias" / "gpu", root / "direct", exposed, Path("gpu"), Path("/"), Path("/mnt/d")):
                with self.subTest(path=path), self.assertRaises(train.gate.ValidationError):
                    with train.gpu_lease(path):
                        self.fail("unsafe lease acquired")
            self.assertEqual(list(actual.iterdir()), [])
            blocked = subprocess.run([
                sys.executable, "-B", str(SCRIPTS / "train_local.py"), "train",
                "--base", actual, "--bas", exposed, "--dataset", actual, "--run-dir", root / "run",
                "--revision", "a" * 40, "--dataset-sha256", "b" * 64, "--allow-license", "CC0-1.0",
            ], capture_output=True, timeout=5)
            self.assertEqual(blocked.returncode, 2)
            self.assertIn(b"unrecognized arguments: --bas", blocked.stderr)
            self.assertFalse((root / "run").exists())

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
