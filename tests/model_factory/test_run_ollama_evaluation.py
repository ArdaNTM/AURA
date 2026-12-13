from __future__ import annotations

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "model_factory" / "run_ollama_evaluation.py"
sys.path.insert(0, str(SCRIPT.parent))
import produce_gguf as produce
sys.path.remove(str(SCRIPT.parent))
from test_inspect_gguf import candidate as gguf_fixture

BASE = "qwen3:4b-instruct-2507-q4_K_M"
CANDIDATE = "aura-candidate:q4"
CORRECT = ["İki", "Işık"]
PROMPTS = ["Yalnızca iki yaz", "Yalnızca ışık yaz"]


class OfflineHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, code, payload):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        if code == 302:
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/unexpected")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.server.paths.append(self.path)
        if self.path != "/api/tags":
            return self.send(404, {})
        if self.server.mode == "redirect":
            return self.send(302, {})
        models = [
            {"name": name, "digest": digit * 64, "details": {"format": "gguf"}}
            for name, digit in [(BASE, "a"), (self.server.candidate_tag, "b")]
        ]
        if self.server.mode == "cloud":
            models[1].update(remote_model="other-model", remote_host="https://invalid.invalid")
        if self.server.mode == "swap" and len(self.server.chat) >= 2:
            models[1]["digest"] = "c" * 64
        return self.send(200, {"models": models})

    def do_POST(self):
        self.server.paths.append(self.path)
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show":
            if data != {"model": self.server.candidate_tag, "verbose": False}:
                return self.send(422, {})
            reported = self.server.blob_sha
            if self.server.mode == "wrong-blob" or (self.server.mode == "changed-blob" and self.server.chat):
                reported = "f" * 64
            local = (f"/srv/SECRET_HOME/models/blobs/sha256-{reported}"
                     if self.server.mode != "remote-from" else f"https://invalid.invalid/blobs/sha256-{reported}")
            modelfile = f"# stock local Modelfile\nFROM {local}\n"
            if self.server.mode == "with-adapter":
                modelfile += "ADAPTER another.safetensors\n"
            return self.send(200, {"modelfile": modelfile,
                                    "details": {"format": "gguf", "quantization_level": "Q4_K_M"}})
        if self.path != "/api/chat":
            return self.send(404, {})
        self.server.chat.append(data)
        idx = PROMPTS.index(data["messages"][0]["content"])
        reply = ["  İKİ ", "IŞIK"][idx]
        if self.server.mode == "regression" and data["model"] == self.server.candidate_tag and idx == 0:
            reply = "sentetik yanlış"
        if self.server.mode == "both-fail" and idx == 1:
            reply = "sentetik yanlış"
        return self.send(200, {"model": data["model"], "done": True, "done_reason": "stop",
                               "message": {"role": "assistant", "content": reply}})


class OllamaEvaluationCli(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.TemporaryDirectory()
        self.addCleanup(self.root.cleanup)
        self.cases = Path(self.root.name) / "heldout.jsonl"
        with self.cases.open("w", encoding="utf-8") as file:
            for i, prompt in enumerate(PROMPTS):
                row = dict(id=f"confidential-id-{i}", lang="tr", split="test", approved=True, privacy_reviewed=True,
                           critical=i == 0, prompt=prompt, accepted_answers=[CORRECT[i]])
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.api = ThreadingHTTPServer(("127.0.0.1", 0), OfflineHandler)
        self.api.paths, self.api.chat, self.api.mode = [], [], "normal"
        self.api.candidate_tag = CANDIDATE
        self.worker = threading.Thread(target=self.api.serve_forever, daemon=True)
        self.worker.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.api.shutdown()
        self.worker.join(3)
        self.api.server_close()

    def cli(self, *, candidate="b" * 64, cases_sha256=None, binding=()):
        env = dict(os.environ, HTTP_PROXY="http://127.0.0.1:1", ALL_PROXY="http://127.0.0.1:1", NO_PROXY="")
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--cases", str(self.cases),
             "--cases-sha256", cases_sha256 or hashlib.sha256(self.cases.read_bytes()).hexdigest(),
             "--baseline-tag", BASE, "--candidate-tag", self.api.candidate_tag,
             "--baseline-digest", "a" * 64, "--candidate-digest", candidate,
             "--port", str(self.api.server_port), "--timeout", "3", *binding],
            env=env, text=True, capture_output=True, timeout=8,
        )

    def transfer_binding(self):
        path = Path(self.root.name) / "transfer"
        path.mkdir(mode=0o700)
        for label, code in (("Q4_K_M", 15), ("Q5_K_M", 17)):
            name = f"aura-qwen3-4b-{label}.gguf"
            (path / name).write_bytes(gguf_fixture(quant=code))
            (path / f"Modelfile.{label}").write_text(produce.modelfile(name, 2048))
        for name in ("LICENSE", produce.CHANGES):
            (path / name).write_text("fixture")
        files = {name: produce.file_summary(path / name) for name in produce.RELEASE_NAMES}
        manifest = path / produce.MANIFEST
        produce.write_json(manifest, {"schema": 1, "model": produce.MODEL_ID, "revision": "a" * 40,
                                     "llama_commit": produce.LLAMA_COMMIT, "files": files})
        manifest_sha = hashlib.sha256(manifest.read_bytes()).hexdigest()
        self.api.candidate_tag = f"aura-local:{manifest_sha}-q4_k_m"
        self.api.blob_sha = files["aura-qwen3-4b-Q4_K_M.gguf"]["sha256"]
        return ("--candidate-transfer", str(path), "--candidate-transfer-sha256", manifest_sha,
                "--candidate-quantization", "Q4_K_M")

    @unittest.skipUnless(sys.platform == "linux", "Release transfer selection is Linux-only")
    def test_real_cli_connects_registry_tag_to_exact_transfer_blob_before_and_after_eval(self):
        args = self.transfer_binding()
        result = self.cli(binding=args)
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(self.api.paths.count("/api/show"), 2)
        self.assertEqual(len(self.api.chat), 4)
        self.assertEqual(receipt["candidate_transfer_sha256"], args[3])
        self.assertEqual(receipt["candidate_gguf_sha256"], self.api.blob_sha)
        self.assertEqual(receipt["candidate_quantization"], "Q4_K_M")
        self.assertIn("transfer_bound", receipt["scope"])
        self.assertNotIn("SECRET_HOME", result.stdout + result.stderr)

    @unittest.skipUnless(sys.platform == "linux", "Release transfer selection is Linux-only")
    def test_transfer_bound_eval_does_not_send_prompts_to_wrong_or_extra_weights(self):
        args = self.transfer_binding()
        for mode, count in (("wrong-blob", 0), ("with-adapter", 0), ("remote-from", 0), ("changed-blob", 4)):
            with self.subTest(mode=mode):
                self.api.mode = mode
                self.api.chat.clear()
                result = self.cli(binding=args)
                self.assertEqual(result.returncode, 2, result)
                self.assertEqual(len(self.api.chat), count)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("SECRET_HOME", result.stderr)

    def test_runs_both_installed_models_with_identical_options_and_private_aggregate(self):
        actual = self.cli()
        self.assertEqual(actual.returncode, 0, actual)
        result = json.loads(actual.stdout)
        self.assertEqual(result["status"], "no_observed_regression")
        self.assertEqual(result["candidate_passed"], 2)
        self.assertEqual(self.api.paths.count("/api/chat"), 4)
        self.assertEqual([x["model"] for x in self.api.chat], [BASE, CANDIDATE, CANDIDATE, BASE])
        self.assertTrue(all(x["options"] == result["options"] and x["stream"] is False for x in self.api.chat))
        self.assertNotIn("confidential-id", actual.stdout)
        for prompt in PROMPTS:
            self.assertNotIn(prompt, actual.stdout)
        self.assertGreaterEqual(result["candidate_full_request"]["p95_ms"], 0)

    def test_model_major_keeps_cases_together_and_fails_closed_on_changed_pin(self):
        result = self.cli(binding=("--evaluation-order", "model-major"))
        self.assertEqual(result.returncode, 0, result.stderr)
        receipt = json.loads(result.stdout)
        self.assertEqual(receipt["evaluation_order"], "model-major")
        self.assertEqual(receipt["candidate_passed"], 2)
        self.assertEqual([(x["model"], x["messages"][0]["content"]) for x in self.api.chat],
                         [(tag, prompt) for tag in (BASE, CANDIDATE) for prompt in PROMPTS])
        self.assertNotIn("confidential-id", result.stdout)
        self.api.chat.clear()
        self.api.mode = "swap"
        result = self.cli(binding=("--evaluation-order", "model-major"))
        self.assertEqual(result.returncode, 2, result)
        self.assertEqual(result.stdout, "")
        self.assertEqual([x["model"] for x in self.api.chat], [BASE, BASE])

    def test_critical_regression_and_minimum_absolute_quality_hold_for_review(self):
        for mode, failed in (("regression", 1), ("both-fail", 0)):
            self.api.mode = mode
            result = self.cli()
            self.assertEqual(result.returncode, 3, result)
            data = json.loads(result.stdout)
            self.assertEqual(data["candidate_critical_failed"], failed)
            self.assertEqual(data["status"], "review_required")
        self.assertNotIn("sentetik yanlış", result.stdout)

    def test_wrong_pins_fail_before_sending_prompts(self):
        self.assertEqual(self.cli(cases_sha256="0" * 64).returncode, 2)
        self.assertEqual(self.api.paths, [])
        self.assertEqual(self.cli(candidate="c" * 64).returncode, 2)
        self.assertEqual(self.api.paths, ["/api/tags"])

    def test_cloud_and_redirect_never_send_prompts_or_follow_location(self):
        for mode in ("redirect", "cloud"):
            self.api.mode = mode
            self.assertEqual(self.cli().returncode, 2)
        self.assertEqual(self.api.paths, ["/api/tags", "/api/tags"])

    def test_detects_model_change_after_paired_execution_and_does_not_report_result(self):
        self.api.mode = "swap"
        result = self.cli()
        self.assertEqual(result.returncode, 2, result)
        self.assertEqual(len(self.api.chat), 2)
        self.assertEqual(result.stdout, "")

    @unittest.skipUnless(sys.platform == "linux", "Private review artifact is Linux-only")
    def test_explicit_private_review_includes_only_nonpassing_rows(self):
        target = Path(self.root.name) / "review.ndjson"
        self.api.mode = "regression"
        actual = self.cli(binding=("--private-review-output", str(target)))
        self.assertEqual(actual.returncode, 3, actual)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        raw = target.read_bytes()
        rows = [json.loads(line) for line in raw.splitlines()]
        self.assertEqual(rows, [{
            "id": "confidential-id-0", "critical": True,
            "baseline": {"passed": True, "reply": "  İKİ ", "review_text_truncated": False},
            "candidate": {"passed": False, "reply": "sentetik yanlış", "review_text_truncated": False},
        }])
        self.assertNotIn("confidential-id", actual.stdout)
        self.assertNotIn("sentetik yanlış", actual.stdout)
        self.assertEqual(json.loads(actual.stdout)["private_review"], {
            "nonpassing_cases": 1, "sha256": hashlib.sha256(raw).hexdigest(),
        })
        calls = len(self.api.chat)
        self.assertEqual(self.cli(binding=("--private-review-output", str(target))).returncode, 2)
        self.assertEqual(target.read_bytes(), raw)
        self.assertEqual(len(self.api.chat), calls)

    @unittest.skipUnless(sys.platform == "linux", "Private review artifact is Linux-only")
    def test_private_review_unpublished_when_model_pin_changes(self):
        target = Path(self.root.name) / "review.ndjson"
        self.api.mode = "swap"
        result = self.cli(binding=("--private-review-output", str(target)))
        self.assertEqual(result.returncode, 2, result)
        self.assertEqual(result.stdout, "")
        self.assertFalse(target.exists())
        self.assertEqual(list(target.parent.glob(".evaluation-*")), [])
