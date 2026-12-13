from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "model_factory"
sys.path.insert(0, str(SCRIPTS))
import produce_gguf as produce
import train_local as training
sys.path.remove(str(SCRIPTS))


class ProduceGgufTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    @unittest.skipUnless(sys.platform == "linux", "Atomic publication requires Linux")
    def test_fetch_source_checks_detached_pin_and_keeps_existing_tree(self):
        upstream = self.root / "upstream"
        upstream.mkdir()
        real_run = subprocess.run

        def run_git(*args):
            return real_run(["git", "-C", str(upstream), *args], check=True, capture_output=True, text=True).stdout.strip()

        run_git("init", "--template=")
        (upstream / "convert_hf_to_gguf.py").write_text("# test converter\n", encoding="utf-8")
        run_git("add", "convert_hf_to_gguf.py")
        run_git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m", "Pinned source")
        commit = run_git("rev-parse", "HEAD")
        output = self.root / "downloaded"
        args = SimpleNamespace(output=output)
        calls = []

        def fixture_git(cmd, **kwargs):
            calls.append(cmd)
            if "fetch" in cmd:
                self.assertIn("protocol.allow=never", cmd)
                self.assertIn("protocol.https.allow=always", cmd)
                self.assertEqual(cmd[-2:], [produce.LLAMA_UPSTREAM, produce.LLAMA_COMMIT])
                self.assertEqual(kwargs["env"]["GIT_CONFIG_GLOBAL"], "/dev/null")
                for name in ("HOME", "XDG_CONFIG_HOME"):
                    config = Path(kwargs["env"][name])
                    self.assertFalse(list(config.iterdir()))
                    self.assertEqual(config.stat().st_mode & 0o777, 0o700)
                    self.assertEqual(config.parent, Path(cmd[cmd.index("-C") + 1]).parent)
                cmd = ["git", "-c", "protocol.file.allow=always", *cmd[1:-2],
                       upstream.as_uri(), commit]
            return real_run(cmd, **kwargs)

        with patch.object(produce.subprocess, "run", side_effect=fixture_git):
            # The fetch succeeds with different bytes, but does not publish
            # or check out, and the same output remains available for retry.
            with self.assertRaisesRegex(produce.Invalid, "eşleşmiyor"):
                produce.fetch_source(args)
            self.assertFalse(output.exists())
            self.assertFalse(list(self.root.glob(".aura-llama-source-*")))
            self.assertFalse(any("checkout" in cmd for cmd in calls))
            with patch.object(produce, "LLAMA_COMMIT", commit):
                self.assertEqual(produce.fetch_source(args),
                                 {"status": "source_fetched_not_built", "llama_commit": commit})
                self.assertEqual(output.stat().st_mode & 0o777, 0o700)
                self.assertEqual(produce.llama_source(output), output)
                before = len(calls)
                with self.assertRaisesRegex(produce.Invalid, "üzerine yazılmadı"):
                    produce.fetch_source(args)
                self.assertEqual(len(calls), before)

    def verify_cli(self, directory, sha):
        return subprocess.run([sys.executable, "-B", str(SCRIPTS / "produce_gguf.py"),
                               "verify-transfer", "--directory", str(directory),
                               "--manifest-sha256", sha],
                              capture_output=True, text=True, timeout=5)

    def synthetic_transfer(self):
        out = self.root / "transfer"
        out.mkdir()
        for name in produce.RELEASE_NAMES:
            (out / name).write_bytes(b"synthetic " + name.encode("ascii"))
        produce.write_json(out / produce.MANIFEST,
                           {"schema": 1, "model": produce.MODEL_ID, "revision": "a" * 40,
                            "llama_commit": produce.LLAMA_COMMIT, "files": {
                                name: produce.file_summary(out / name) for name in produce.RELEASE_NAMES
                            }})
        return out, produce.file_summary(out / produce.MANIFEST)["sha256"]

    def test_receiving_cli_detects_tampering_and_keeps_paths_private(self):
        out, digest = self.synthetic_transfer()
        ok = self.verify_cli(out, digest)
        self.assertEqual(ok.returncode, 0)
        self.assertEqual(json.loads(ok.stdout)["status"], "transfer_bytes_verified_not_model_accepted")
        manifest_wrong = self.verify_cli(out, "0" * 64)
        self.assertEqual(manifest_wrong.returncode, 2)
        (out / "aura-qwen3-4b-Q5_K_M.gguf").write_bytes(b"changed")
        wrong = self.verify_cli(out, digest)
        self.assertEqual(wrong.returncode, 2)
        self.assertNotIn(str(out), wrong.stderr)
        self.assertEqual(wrong.stdout, "")

    def test_receiving_cli_rejects_extras_and_symlink(self):
        out, digest = self.synthetic_transfer()
        extra = out / "calibration.txt"
        extra.write_bytes(b"should never travel")
        self.assertEqual(self.verify_cli(out, digest).returncode, 2)
        saved = self.root / "external"
        model = out / "aura-qwen3-4b-Q4_K_M.gguf"
        model.rename(saved)
        model.symlink_to(saved)
        extra.unlink()
        self.assertEqual(self.verify_cli(out, digest).returncode, 2)

    def test_publication_does_not_replace_existing_or_expose_scratch(self):
        target = self.root / "target"
        with produce.publish_dir(target) as stage:
            self.assertFalse(target.exists())
            (stage / "normal").write_bytes(b"ready")
            (stage / ".private-calibration.txt").write_bytes(b"private")
        self.assertEqual([x.name for x in target.iterdir()], ["normal"])
        with self.assertRaises(FileExistsError):
            with produce.publish_dir(target):
                self.fail("reserved output must stay unchanged")
        self.assertEqual((target / "normal").read_bytes(), b"ready")

    def test_failed_operation_does_not_publish_partial_artifact(self):
        target = self.root / "target"
        with self.assertRaises(produce.Invalid):
            with produce.publish_dir(target) as stage:
                (stage / "partial.tmp").write_bytes(b"incomplete")
                raise produce.Invalid("failed")
        self.assertFalse(target.exists())

    def test_concurrent_destination_is_not_replaced_even_if_empty(self):
        target = self.root / "target"
        with self.assertRaises(FileExistsError):
            with produce.publish_dir(target) as stage:
                (stage / "normal").write_bytes(b"ready")
                target.mkdir(mode=0o700)
                original = target.stat().st_ino
        self.assertEqual(target.stat().st_ino, original)
        self.assertEqual(list(target.iterdir()), [])

    @unittest.skipUnless(sys.platform == "linux", "Atomic GGUF publication requires Linux")
    def test_sigkill_leaves_final_name_free_for_same_output_retry(self):
        import select
        import signal

        target = self.root / "target"
        script = """
import sys
import time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import produce_gguf as produce
with produce.publish_dir(Path(sys.argv[2])) as stage:
    (stage / ".private-calibration.txt").write_bytes(b"interrupted")
    (stage / "partial.gguf").write_bytes(b"partial")
    print("weight-write-started", flush=True)
    time.sleep(120)
"""
        with subprocess.Popen([sys.executable, "-B", "-c", script, str(SCRIPTS), str(target)],
                              stdout=subprocess.PIPE) as proc:
            try:
                self.assertTrue(select.select([proc.stdout], [], [], 5)[0])
                self.assertEqual(proc.stdout.readline(), b"weight-write-started\n")
            finally:
                proc.kill()
                self.assertEqual(proc.wait(timeout=5), -signal.SIGKILL)
        self.assertFalse(target.exists())
        with produce.publish_dir(target) as stage:
            (stage / "final.gguf").write_bytes(b"ready")
        self.assertEqual({p.name for p in target.iterdir()}, {"final.gguf"})

    @unittest.skipUnless(sys.platform == "linux", "Atomic toolchain publication requires Linux")
    def test_build_retries_same_target_and_publishes_only_executable_tools(self):
        target = self.root / "toolchain"
        source = self.root / "llama"
        source.mkdir(mode=0o700)
        args = SimpleNamespace(llama_src=source, build_dir=target, jobs=2)
        calls = []

        def cmake(label, command, workspace):
            self.assertFalse(target.exists())
            calls.append(workspace)
            (workspace / "CMakeCache.txt").write_text(str(workspace))
            tools = workspace / "bin"
            tools.mkdir(exist_ok=True)
            helper = tools / produce.TOOLS[0]
            helper.write_bytes(b"unfinished")
            raise produce.Invalid("configure failed after writing private files")

        with patch.object(produce, "llama_source", return_value=source), \
                patch.object(produce.shutil, "which", return_value="/usr/bin/cmake"), \
                patch.object(produce, "invoke", side_effect=cmake):
            with self.assertRaises(produce.Invalid):
                produce.build(args)
        self.assertFalse(target.exists())
        self.assertFalse(calls[0].exists())

        def finish(label, command, workspace):
            self.assertFalse(target.exists())
            if "--build" not in command:
                (workspace / "CMakeCache.txt").write_text(str(workspace))
                return
            tools = workspace / "bin"
            tools.mkdir()
            for binary in produce.TOOLS:
                path = tools / binary
                path.write_bytes(b"#!/bin/sh\nprintf '%s' tool-ready\n")
                path.chmod(0o700)

        with patch.object(produce, "llama_source", return_value=source), \
                patch.object(produce.shutil, "which", return_value="/usr/bin/cmake"), \
                patch.object(produce, "invoke", side_effect=finish) as invokes:
            receipt = produce.build(args)
            with self.assertRaises(FileExistsError):
                produce.build(args)
            self.assertEqual(invokes.call_count, 2)
        self.assertEqual(receipt["llama_commit"], produce.LLAMA_COMMIT)
        self.assertEqual({path.name for path in target.iterdir()}, {"bin", "aura-build.json"})
        for tool in produce.build_tools(target):
            result = subprocess.run([tool], check=True, capture_output=True, timeout=5)
            self.assertEqual(result.stdout, b"tool-ready")

    @unittest.skipUnless(sys.platform == "linux", "Atomic toolchain setup requires Linux")
    def test_setup_tools_reuses_source_and_tools_with_retry_and_never_overwrites(self):
        import fcntl

        workspace = self.root / "private workspace"
        workspace.mkdir(mode=0o700)
        source = workspace / "llama-source"
        target = workspace / "llama-tools"
        args = SimpleNamespace(workspace=workspace, jobs=3)
        real_run = subprocess.run
        upstream = self.root / "actual local git fixture"
        upstream.mkdir()

        def run_git(*command):
            return real_run(["git", "-C", str(upstream), *command], check=True,
                            capture_output=True, text=True).stdout.strip()

        run_git("init", "--template=")
        (upstream / "convert_hf_to_gguf.py").write_text("# local fixture\n")
        run_git("add", "convert_hf_to_gguf.py")
        run_git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                "commit", "-m", "Pinned source")
        commit = run_git("rev-parse", "HEAD")
        fetches = 0

        def redirected_fixture_fetch(command, **kwargs):
            nonlocal fetches
            if "fetch" in command:
                fetches += 1
                self.assertEqual(command[-2:], [produce.LLAMA_UPSTREAM, commit])
                command = ["git", "-c", "protocol.file.allow=always", *command[1:-2],
                           upstream.as_uri(), commit]
            return real_run(command, **kwargs)

        fail_build = True
        phases = []

        def fixture_build(label, command, folder):
            phases.append(label)
            if "--build" in command:
                self.assertIn("3", command)
                if fail_build:
                    raise produce.Invalid("controlled interruption")
                tools = folder / "bin"
                tools.mkdir()
                for name in produce.TOOLS:
                    binary = tools / name
                    binary.write_bytes(b"#!/bin/sh\nprintf '%s' tools-setup-ready\n")
                    binary.chmod(0o700)

        with patch.object(produce, "LLAMA_COMMIT", commit), \
                patch.object(produce.subprocess, "run", side_effect=redirected_fixture_fetch), \
                patch.object(produce.shutil, "which", return_value="/usr/bin/cmake"), \
                patch.object(produce, "invoke", side_effect=fixture_build):
            import os
            fd = os.open(workspace, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                with self.assertRaisesRegex(produce.Invalid, "başka bir hazırlık"):
                    produce.setup_tools(args)
            finally:
                os.close(fd)
            self.assertEqual(fetches, 0)
            with self.assertRaisesRegex(produce.Invalid, "controlled interruption"):
                produce.setup_tools(args)
            self.assertTrue(source.is_dir())
            self.assertFalse(target.exists())
            fail_build = False
            result = produce.setup_tools(args)
            self.assertEqual(result, {"status": "toolchain_ready", "llama_commit": commit,
                                      "source_dir": source.name, "build_dir": target.name,
                                      "source_reused": True, "tools_reused": False})
            self.assertTrue(produce.setup_tools(args)["tools_reused"])
            self.assertEqual(fetches, 1)
            self.assertEqual(len(phases), 4)
            self.assertEqual({name.name for name in workspace.iterdir()}, {source.name, target.name})
            path = Path(produce.build_tools(target)[0])
            self.assertEqual(real_run([path], check=True, capture_output=True).stdout, b"tools-setup-ready")
            path.write_bytes(b"tampered")
            with self.assertRaisesRegex(produce.Invalid, "özetleri"):
                produce.setup_tools(args)
            self.assertEqual(path.read_bytes(), b"tampered")
            self.assertEqual(len(phases), 4)

    def test_wrong_base_or_pickle_refused_before_loading_runtime(self):
        base, adapter = (self.root / name for name in ("model", "adapter"))
        base.mkdir()
        adapter.mkdir()
        produce.write_json(base / ".aura-source.json",
                           {"schema": 1, "repo_id": produce.MODEL_ID, "revision": "1" * 40})
        args = [sys.executable, "-B", str(SCRIPTS / "produce_gguf.py"), "merge",
                "--base", str(base), "--adapter", str(adapter), "--output", str(self.root / "merged")]
        def reject(message):
            result = subprocess.run(args, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertIn(message, result.stderr)
            self.assertNotIn(str(base), result.stderr)
            self.assertFalse((self.root / "merged").exists())
        produce.write_json(adapter / "adapter_config.json",
                           {"peft_type": "LORA", "task_type": "CAUSAL_LM",
                            "base_model_name_or_path": str(self.root / "other")})
        reject("ait değil")
        (adapter / "adapter_config.json").unlink()
        produce.write_json(adapter / "adapter_config.json",
                           {"peft_type": "LORA", "task_type": "CAUSAL_LM",
                            "base_model_name_or_path": str(base)})
        (adapter / "adapter_model.bin").write_bytes(b"not safe")
        reject("safetensors")

    def completed_training(self):
        run, base = self.root / "run", self.root / "base"
        for directory in (run, base, run / "adapter", run / "checkpoints", run / "checkpoints/checkpoint-2"):
            directory.mkdir(mode=0o700)
        dataset = self.root / "approved-input.parquet"
        dataset.write_bytes(b"synthetic locked bytes")
        identity = {"schema": 1, "repo_id": produce.MODEL_ID, "revision": "a" * 40,
                    "dataset_sha256": produce.file_summary(dataset)["sha256"], "licenses": ["CC0-1.0"],
                    "precision": "bf16", "max_steps": 2, "profile": "qlora-nf4-r8-v1"}
        produce.write_json(base / ".aura-source.json", {k: identity[k] for k in ("schema", "repo_id", "revision")})
        produce.write_json(run / "aura-run.json", identity)
        produce.write_json(run / "adapter/aura-adapter.json", identity)
        (run / "adapter/adapter_model.safetensors").write_bytes(b"synthetic adapter")
        checkpoint = run / "checkpoints/checkpoint-2"
        for name in training.CHECKPOINT_FILES:
            (checkpoint / name).write_bytes(b'{"global_step":2}')
        (checkpoint / training.DONE).write_bytes(b'{"step":2}')
        args = SimpleNamespace(run_dir=run, base=base, dataset=dataset, output=self.root / "transfer",
                               llama_src=base, build_dir=base, context=256, runtime_context=4096,
                               chunks=4, threads=2)
        return args, identity

    def write_fixture_calibration(self, call, path):
        self.assertEqual(call.merged.name, "base")
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        path.write_bytes(b"approved calibration text")
        return 12

    @unittest.skipUnless(sys.platform == "linux", "The production training lock is Linux-only")
    def test_invalid_calibration_is_rejected_without_bf16_merge(self):
        args, _ = self.completed_training()
        for prepare_only in (False, True):
            with self.subTest(prepare_only=prepare_only):
                args.prepare_only = prepare_only
                def reject(call, path):
                    self.write_fixture_calibration(call, path)
                    raise produce.Invalid("Importance Matrix için en az sekiz onaylı calibration kaydı gerekli.")
                with patch.object(produce, "llama_source", return_value=args.llama_src), \
                        patch.object(produce, "build_tools"), patch.object(produce, "invoke") as merger, \
                        patch.object(produce, "write_calibration", side_effect=reject) as calibrator:
                    with self.assertRaisesRegex(produce.Invalid, "sekiz"):
                        produce.from_run(args)
                calibrator.assert_called_once()
                merger.assert_not_called()
                self.assertFalse(args.output.exists())
                self.assertFalse(list(self.root.glob(".aura-run-merge-*")))

    def test_conversion_uses_prepared_corpus_once_and_removes_plaintext(self):
        corpus = self.root / "private.txt"
        corpus.write_bytes(b"approved calibration text")
        stage = self.root / "work"
        stage.mkdir(mode=0o700)
        args = SimpleNamespace(merged=self.root / "merged", context=256, chunks=4, threads=2,
                               _calibration=(corpus, 12))

        def invoke(label, command, folder):
            self.assertEqual(folder, stage)
            self.assertEqual((stage / ".private-calibration.txt").read_bytes(), b"approved calibration text")
            if label == "Importance Matrix":
                self.assertEqual(command[command.index("-f") + 1], ".private-calibration.txt")

        with patch.object(produce, "invoke", side_effect=invoke) as invocations, \
                patch.object(produce, "write_calibration") as calibrator, \
                patch.object(produce, "imatrix_chunks", return_value=4):
            self.assertEqual(produce.conversion(args, self.root, "imatrix", stage,
                                                bf16_name="model", matrix_name="matrix"), (12, 4))
        self.assertEqual(invocations.call_count, 2)
        calibrator.assert_not_called()
        self.assertFalse(corpus.exists())
        self.assertFalse((stage / ".private-calibration.txt").exists())

    @unittest.skipUnless(sys.platform == "linux", "The production training lock is Linux-only")
    def test_completed_run_production_chains_private_merge_and_pinned_calibration(self):
        args, identity = self.completed_training()
        private = []

        def merge(label, command, folder):
            self.assertEqual(label, "BF16 birleştirme")
            self.assertEqual(command, [
                sys.executable, "-B", str(SCRIPTS / "produce_gguf.py"), "merge",
                "--base", str(args.base), "--adapter", str(args.run_dir / "adapter"),
                "--output", str(folder / "merged"),
            ])
            (folder / "merged").mkdir(mode=0o700)
            private.append(folder)
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)

        def quantize(call):
            self.assertEqual(call.dataset_sha256, identity["dataset_sha256"])
            self.assertEqual(call.allow_license, identity["licenses"])
            self.assertTrue(call.merged.is_dir())
            corpus, rows = call._calibration
            self.assertEqual(corpus.read_bytes(), b"approved calibration text")
            self.assertEqual(rows, 12)
            return {"status": "generated_not_model_accepted"}

        with patch.object(produce, "llama_source", return_value=args.llama_src), \
                patch.object(produce, "build_tools"), patch.object(produce, "invoke", side_effect=merge), \
                patch.object(produce, "quantize", side_effect=quantize), \
                patch.object(produce, "write_calibration", side_effect=self.write_fixture_calibration) as calibrator:
            receipt = produce.from_run(args)
        calibrator.assert_called_once()
        self.assertEqual(receipt["source_optimizer_steps"], 2)
        self.assertEqual(receipt["adapter_sha256"], produce.file_summary(
            args.run_dir / "adapter/adapter_model.safetensors")["sha256"])
        self.assertEqual(len(private), 1)
        self.assertFalse(private[0].exists())

    @unittest.skipUnless(sys.platform == "linux", "The production training lock is Linux-only")
    def test_prepare_from_run_publishes_pinned_reusable_output_then_quantizes_without_merging(self):
        args, identity = self.completed_training()
        args.prepare_only = True
        args.output = self.root / "private-bf16"
        merged_dirs = []

        def merge(label, command, folder):
            self.assertEqual(label, "BF16 birleştirme")
            merged = Path(command[-1])
            self.assertEqual(merged.parent, folder)
            merged.mkdir(mode=0o700)
            merged_dirs.append(merged)
            produce.write_json(merged / ".aura-merge.json", {
                "schema": 1, "model": produce.MODEL_ID, "revision": identity["revision"], "dtype": "BF16",
            })
            (merged / "LICENSE").write_bytes(b"Apache License\nVersion 2.0\n")

        def convert(call, _source, _imatrix, stage, *, bf16_name, matrix_name):
            self.assertEqual(call.dataset_sha256, identity["dataset_sha256"])
            self.assertEqual(call.allow_license, identity["licenses"])
            (stage / bf16_name).write_bytes(b"test bf16 payload")
            (stage / matrix_name).write_bytes(b"test matrix payload")
            return 12, 4

        def produce_pair(call, stage, *, bf16, matrix, **values):
            self.assertEqual((stage / bf16).read_bytes(), b"test bf16 payload")
            self.assertEqual((stage / matrix).read_bytes(), b"test matrix payload")
            self.assertEqual(values["revision"], identity["revision"])
            manifest = {"schema": 1, "revision": values["revision"]}
            produce.write_json(stage / produce.MANIFEST, manifest)
            return manifest

        with patch.object(produce, "llama_source", return_value=args.llama_src), \
                patch.object(produce, "build_tools", return_value=("imatrix", "quant")), \
                patch.object(produce, "invoke", side_effect=merge) as merger, \
                patch.object(produce, "conversion", side_effect=convert) as converter, \
                patch.object(produce, "write_calibration", side_effect=self.write_fixture_calibration), \
                patch.object(produce, "imatrix_chunks", return_value=4), \
                patch.object(produce, "produce_pair", side_effect=produce_pair):
            receipt = produce.from_run(args)
            self.assertEqual(receipt["status"], "local_preparation_saved_not_transferable")
            self.assertEqual(receipt["source_optimizer_steps"], 2)
            self.assertFalse(merged_dirs[0].exists())
            self.assertEqual(args.output.stat().st_mode & 0o777, 0o700)
            self.assertFalse((args.output / produce.MANIFEST).exists())
            quant = SimpleNamespace(prepared=args.output, build_dir=args.build_dir, threads=args.threads,
                                    runtime_context=args.runtime_context, output=self.root / "transfer",
                                    preparation_sha256=receipt["preparation_sha256"])
            report = produce.quantize_prepared(quant)
            self.assertEqual(report["status"], "generated_not_model_accepted")
            merger.assert_called_once()
            converter.assert_called_once()
            self.assertEqual({p.name for p in quant.output.iterdir()}, {produce.MANIFEST})

    @unittest.skipUnless(sys.platform == "linux", "The production training lock is Linux-only")
    def test_from_run_cli_refuses_wrong_parquet_and_incomplete_final_checkpoint_before_merge(self):
        args, _ = self.completed_training()
        cli = [sys.executable, "-B", str(SCRIPTS / "produce_gguf.py"), "from-run",
               "--run-dir", str(args.run_dir), "--base", str(args.base),
               "--llama-src", str(args.llama_src), "--build-dir", str(args.build_dir),
               "--dataset", str(args.dataset), "--output", str(args.output)]
        original = args.dataset.read_bytes()
        args.dataset.write_bytes(b"unapproved")
        result = subprocess.run(cli, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn("SHA-256", result.stderr)
        self.assertNotIn(str(args.dataset), result.stderr)
        self.assertFalse(args.output.exists())
        args.dataset.write_bytes(original)
        (args.run_dir / "checkpoints/checkpoint-2/.aura-checkpoint-complete").unlink()
        result = subprocess.run(cli, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Devam noktası eksik", result.stderr)
        self.assertFalse(args.output.exists())

    @unittest.skipUnless(sys.platform == "linux", "The production training lock is Linux-only")
    def test_from_run_failed_merge_child_never_starts_conversion(self):
        args, _ = self.completed_training()
        # Launch the real merge CLI. This fixture has no adapter configuration,
        # so the child's existing checks fail before opening weights.
        with patch.object(produce, "llama_source", return_value=args.llama_src), \
                patch.object(produce, "build_tools"), \
                patch.object(produce, "quantize") as quantize, \
                patch.object(produce, "write_calibration", side_effect=self.write_fixture_calibration):
            with self.assertRaisesRegex(produce.Invalid, "BF16 birleştirme başarısız"):
                produce.from_run(args)
        quantize.assert_not_called()
        self.assertFalse(args.output.exists())
        self.assertFalse(list(self.root.glob(".aura-run-merge-*")))
        self.assertTrue((args.run_dir / "adapter/adapter_model.safetensors").exists())

    @unittest.skipUnless(sys.platform == "linux", "Atomic checkpoint requires Linux")
    def test_interrupted_q5_reuses_verified_q4_without_publish_or_aliasing(self):
        prepared = self.root / "prepared"
        prepared.mkdir(mode=0o700)
        files = {produce.PREPARED_BF16: b"bf16", produce.PREPARED_MATRIX: b"matrix",
                 "LICENSE": b"Apache License\nVersion 2.0\n"}
        for path, data in files.items():
            (prepared / path).write_bytes(data)
        receipt = prepared / produce.PREPARATION
        produce.write_json(receipt, {
            "schema": 1, "model": produce.MODEL_ID, "revision": "a" * 40, "dtype": "BF16",
            "llama_commit": produce.LLAMA_COMMIT, "calibration_rows": 8, "calibration_chunks": 4,
            "files": {name: produce.file_summary(prepared / name) for name in files},
        })
        tools = self.root / "build"
        tools.mkdir(mode=0o700)
        quant = tools / "tool"
        quant.write_bytes(b"pinned quantizer")
        args = SimpleNamespace(prepared=prepared, preparation_sha256=produce.file_summary(receipt)["sha256"],
                               build_dir=tools, output=self.root / "transfer", threads=2, runtime_context=4096,
                               q4_resume_dir=self.root / "private-q4")
        called = []
        reject_q5 = True

        def invoke(label, cmd, cwd):
            called.append(cmd[-2])
            self.assertEqual((cwd / cmd[2]).read_bytes(), b"matrix")
            self.assertEqual((cwd / cmd[3]).read_bytes(), b"bf16")
            if cmd[-2] == "Q5_K_M" and reject_q5:
                raise produce.Invalid("controlled Q5 failure")
            (cwd / cmd[-3]).write_bytes(cmd[-2].encode("ascii"))

        with patch.object(produce, "build_tools", return_value=(None, str(quant))), \
                patch.object(produce, "imatrix_chunks", return_value=4), \
                patch.object(produce, "invoke", side_effect=invoke), \
                patch.object(produce.inspect_gguf, "inspect"):
            with self.assertRaisesRegex(produce.Invalid, "controlled"):
                produce.quantize_prepared(args)
            self.assertEqual(called, ["Q4_K_M", "Q5_K_M"])
            self.assertFalse(args.output.exists())
            cache = args.q4_resume_dir / "aura-qwen3-4b-Q4_K_M.gguf"
            self.assertEqual(cache.read_bytes(), b"Q4_K_M")
            self.assertEqual(len(list(args.q4_resume_dir.iterdir())), 2)
            result = args.output / cache.name
            reject_q5 = False
            args.threads = 3
            with self.assertRaisesRegex(produce.Invalid, "girdileriyle"):
                produce.quantize_prepared(args)
            self.assertEqual(called, ["Q4_K_M", "Q5_K_M"])
            args.threads = 2
            original = cache.read_bytes()
            cache.write_bytes(b"altered")
            with self.assertRaisesRegex(produce.Invalid, "girdileriyle"):
                produce.quantize_prepared(args)
            self.assertFalse(args.output.exists())
            cache.write_bytes(original)
            report = produce.quantize_prepared(args)
            self.assertEqual(called, ["Q4_K_M", "Q5_K_M", "Q5_K_M"])
            self.assertEqual(result.read_bytes(), original)
            self.assertNotEqual(result.stat().st_ino, cache.stat().st_ino)
            self.assertEqual({p.name for p in args.output.iterdir()}, produce.RELEASE_NAMES | {produce.MANIFEST})
            self.assertEqual(self.verify_cli(args.output, report["manifest_sha256"]).returncode, 0)

    def test_quantization_uses_relative_calibration_names_and_publishes_manifest(self):
        source, compiled, merged = (self.root / name for name in ("source", "build", "merged"))
        for path in (source, compiled, merged):
            path.mkdir()
        (compiled / "bin").mkdir()
        for name in produce.TOOLS:
            (compiled / "bin" / name).write_bytes(b"tool fixture")
        produce.write_json(compiled / "aura-build.json", {
            "schema": 1, "llama_commit": produce.LLAMA_COMMIT,
            "tools": {name: produce.file_summary(compiled / "bin" / name) for name in produce.TOOLS}
        })
        produce.write_json(merged / ".aura-merge.json", {
            "schema": 1, "model": produce.MODEL_ID, "revision": "a" * 40, "dtype": "BF16"
        })
        (merged / "LICENSE").write_bytes(b"Apache License\nVersion 2.0\n")
        (merged / "NOTICE").write_bytes(b"synthetic author")
        output = self.root / "transfer"
        args = SimpleNamespace(llama_src=source, build_dir=compiled, merged=merged, output=output,
                               context=512, runtime_context=4096, chunks=4, threads=2)
        calls = []

        def fake_process(label, argv, cwd):
            calls.append(argv)
            if "--outfile" in argv:
                filename = argv[argv.index("--outfile") + 1]
            elif "-o" in argv:
                self.assertEqual(argv[argv.index("-f") + 1], ".private-calibration.txt")
                filename = argv[argv.index("-o") + 1]
                self.assertNotEqual(argv[argv.index("--output-frequency") + 1], "0")
            else:
                self.assertEqual(argv[argv.index("--imatrix") + 1], ".private-imatrix.gguf")
                filename = argv[-3]
            (cwd / filename).write_bytes(b"synthetic artifact")

        def calibration(_args, path):
            path.write_bytes(b"synthetic calibration text")
            return 8

        with patch.object(produce, "llama_source", return_value=source), \
             patch.object(produce, "write_calibration", side_effect=calibration), \
             patch.object(produce, "imatrix_chunks", return_value=4), \
             patch.object(produce, "invoke", side_effect=fake_process), \
             patch.object(produce.inspect_gguf, "inspect") as inspect:
            report = produce.quantize(args)
            prepared = self.root / "private-prepare"
            args.output = prepared
            prep = produce.prepare(args)
            self.assertEqual({p.name for p in prepared.iterdir()},
                             {produce.PREPARED_BF16, produce.PREPARED_MATRIX, produce.PREPARATION, "LICENSE", "NOTICE"})
            self.assertEqual(prepared.stat().st_mode & 0o777, 0o700)
            args.output = self.root / "repeat-transfer"
            args.prepared = prepared
            args.preparation_sha256 = prep["preparation_sha256"]
            calls.clear()
            inspect.reset_mock()
            again = produce.quantize_prepared(args)
            self.assertEqual(again, report)
            self.assertEqual(len(calls), 2)
            self.assertEqual(self.verify_cli(args.output, again["manifest_sha256"]).returncode, 0)
            self.assertNotIn(str(prepared), json.dumps(again))
            (prepared / produce.PREPARED_MATRIX).write_bytes(b"changed")
            args.output = self.root / "bad-transfer"
            with self.assertRaises(produce.Invalid):
                produce.quantize_prepared(args)
            self.assertFalse(args.output.exists())
        self.assertEqual([call[-2] for call in calls[-2:]], ["Q4_K_M", "Q5_K_M"])
        self.assertEqual(inspect.call_count, 2)
        self.assertEqual({p.name for p in output.iterdir()}, produce.RELEASE_NAMES | {produce.MANIFEST, "NOTICE"})
        self.assertNotIn(str(self.root), json.dumps(report))
        self.assertEqual((output / "NOTICE").read_bytes(), b"synthetic author")
        self.assertIn("PARAMETER num_ctx 4096", (output / "Modelfile.Q4_K_M").read_text())
        self.assertEqual(self.verify_cli(output, report["manifest_sha256"]).returncode, 0)
