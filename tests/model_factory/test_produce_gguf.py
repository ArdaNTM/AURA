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
sys.path.remove(str(SCRIPTS))


class ProduceGgufTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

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
            self.assertEqual(list(target.iterdir()), [])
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
