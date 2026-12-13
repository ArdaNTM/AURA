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
BASE = "aura-reference:locked"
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
            for name, digit in [(BASE, "a"), (CANDIDATE, "b")]
        ]
        if self.server.mode == "cloud":
            models[1].update(remote_model="other-model", remote_host="https://invalid.invalid")
        if self.server.mode == "swap" and len(self.server.chat) >= 2:
            models[1]["digest"] = "c" * 64
        return self.send(200, {"models": models})

    def do_POST(self):
        self.server.paths.append(self.path)
        if self.path != "/api/chat":
            return self.send(404, {})
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.chat.append(data)
        idx = PROMPTS.index(data["messages"][0]["content"])
        reply = ["  İKİ ", "IŞIK"][idx]
        if self.server.mode == "regression" and data["model"] == CANDIDATE and idx == 0:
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
        self.worker = threading.Thread(target=self.api.serve_forever, daemon=True)
        self.worker.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.api.shutdown()
        self.worker.join(3)
        self.api.server_close()

    def cli(self, *, candidate="b" * 64, cases_sha256=None):
        env = dict(os.environ, HTTP_PROXY="http://127.0.0.1:1", ALL_PROXY="http://127.0.0.1:1", NO_PROXY="")
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--cases", str(self.cases),
             "--cases-sha256", cases_sha256 or hashlib.sha256(self.cases.read_bytes()).hexdigest(),
             "--baseline-tag", BASE, "--candidate-tag", CANDIDATE,
             "--baseline-digest", "a" * 64, "--candidate-digest", candidate,
             "--port", str(self.api.server_port), "--timeout", "3"],
            env=env, text=True, capture_output=True, timeout=8,
        )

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
