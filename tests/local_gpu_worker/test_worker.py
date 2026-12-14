from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "local_gpu_worker.py"
HANDOFF = SCRIPT.with_name("local_gpu_handoff.py")
TAG = "aura-test:q4"
DIGEST = "1" * 64
ANSWER = "Çalışma tamamlandı."


@contextmanager
def endpoint(mode, *, first_chat_release=None, vram_mib=1536, context_length=2048, model_tag=TAG):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send_json(self, data, status=200):
            body = json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def model(self):
            return {"name": model_tag, "digest": DIGEST, "details": {"format": "gguf"}}

        def do_GET(self):
            calls.append((self.path, None))
            row = self.model()
            if self.path == "/api/tags":
                if mode == "remote":
                    row["remote_host"] = "remote.invalid"
                if mode == "redirect":
                    self.send_json({}, 302)
                    return
                if ((mode == "repin" and any(path == "/api/chat" for path, _ in calls))
                        or (mode == "benchmark-repin" and sum(path == "/api/chat" for path, _ in calls) >= 2)):
                    row["digest"] = "2" * 64
                if mode == "duplicate":
                    self.send_json({"models": [row, row]})
                    return
                self.send_json({"models": [row]})
            elif self.path == "/api/ps":
                if mode == "cold" and not any(path == "/api/chat" for path, _ in calls):
                    self.send_json({"models": []})
                    return
                queried = sum(path == "/api/ps" for path, _ in calls)
                sample = vram_mib * 1024**2
                if mode == "cpu" or (mode == "lost" and queried > 1):
                    sample = 0
                elif mode == "grew" and any(path == "/api/chat" for path, _ in calls):
                    sample *= 2
                row["size_vram"] = sample
                if context_length is not None:
                    row["context_length"] = (context_length * 2 if mode == "context_changed"
                                             and any(path == "/api/chat" for path, _ in calls) else context_length)
                self.send_json({"models": [row]})
            else:
                self.send_json({}, 404)

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, data))
            if mode == "timeout":
                time.sleep(2)
            if first_chat_release is not None and sum(url == "/api/chat" for url, _ in calls) == 1:
                first_chat_release.wait(6)
            result = {"model": model_tag, "done": True, "done_reason": "stop",
                      "message": {"role": "assistant", "content": ANSWER}}
            if data["messages"] == []:
                result["done_reason"] = "load"
            elif mode in {"benchmark", "benchmark-repin", "benchmark-length"}:
                i = sum(url == "/api/chat" for url, _ in calls)
                result["message"]["content"] = ("Ankara.", "12", "SICAK")[i - 1]
                result.update(eval_count=4, prompt_eval_count=31)
                if mode == "benchmark-length" and i == 3:
                    result["done_reason"] = "length"
            elif mode == "tools":
                result["message"]["tool_calls"] = [{"type": "function"}]
            elif mode == "oversized_tokens":
                result["eval_count"] = data["options"]["num_predict"] + 1
            elif mode == "oversized_context":
                result["prompt_eval_count"] = data["options"]["num_ctx"]
                result["eval_count"] = 1
            self.send_json(result)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    try:
        yield server.server_port, calls
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=3)


@unittest.skipUnless(sys.platform == "linux", "Linux/WSL timed worker")
class WorkerCLI(unittest.TestCase):
    def run_worker(self, port, *flags, payload='{"message":"Özel yerel deneme."}'):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--model", TAG, "--digest", DIGEST,
             "--port", str(port), *flags], input=payload, text=True, capture_output=True,
            env={**os.environ, "http_proxy": "http://127.0.0.1:1", "no_proxy": ""},
            timeout=8,
        )

    def assert_blocked(self, result):
        self.assertEqual(result.returncode, 2, result)
        self.assertEqual(result.stdout, "")
        self.assertNotIn(ANSWER, result.stderr)
        self.assertNotIn("Özel yerel deneme.", result.stderr)

    def test_runs_one_bounded_job(self):
        with endpoint("warm") as (port, calls):
            result = self.run_worker(port, "--context", "512", "--max-tokens", "40")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"ok": True, "text": ANSWER, "finish_reason": "stop",
                                                    "ollama_reported_gpu_mib": 1536,
                                                    "ollama_reported_gpu_peak_sample_mib": 1536})
        self.assertEqual([path for path, _ in calls], ["/api/tags", "/api/ps", "/api/chat", "/api/tags", "/api/ps"])
        self.assertEqual(calls[2][1], {
            "model": TAG, "stream": False, "keep_alive": "2m",
            "options": {"num_ctx": 512, "num_predict": 40, "temperature": 0.0},
            "messages": [{"role": "user", "content": "Özel yerel deneme."}],
        })

    def test_never_sends_prompt_without_gpu(self):
        for mode, flags in [("cpu", []), ("cpu", ["--warmup"]), ("cold", [])]:
            with self.subTest(mode=mode, flags=flags), endpoint(mode) as (port, calls):
                self.assert_blocked(self.run_worker(port, *flags))
                self.assertTrue(all(not body or body["messages"] == [] for _, body in calls))

    def test_cold_model_warms_only_when_explicit(self):
        with endpoint("cold") as (port, calls):
            result = self.run_worker(port, "--warmup")
        self.assertEqual(result.returncode, 0, result.stderr)
        chats = [body for path, body in calls if path == "/api/chat"]
        self.assertEqual(len(chats), 2)
        self.assertEqual(chats[0]["messages"], [])
        self.assertEqual(chats[1]["messages"][0]["role"], "user")

    def test_does_not_emit_reply_when_pin_or_residency_changes_or_uses_tools(self):
        for mode in ("repin", "lost", "tools"):
            with self.subTest(mode=mode), endpoint(mode) as (port, calls):
                self.assert_blocked(self.run_worker(port))
                self.assertIn("/api/chat", [path for path, _ in calls])

    def test_rejects_remote_or_ambiguous_model_and_redirect(self):
        for mode in ("remote", "redirect", "duplicate"):
            with self.subTest(mode=mode), endpoint(mode) as (port, calls):
                self.assert_blocked(self.run_worker(port))
                self.assertEqual(calls, [("/api/tags", None)])

    def test_invalid_jobs_fail_before_any_network_call(self):
        for payload in ('{}', '{"message":"a","message":"b"}', '{"message":"a","model":"b"}',
                        '{"message":"' + "ğ" * 4097 + '"}', '{"message":"\\u0000"}'):
            with self.subTest(payload=payload[:100]), endpoint("warm") as (port, calls):
                self.assert_blocked(self.run_worker(port, payload=payload))
                self.assertEqual(calls, [])

    def test_timeout_does_not_emit_partial_reply(self):
        with endpoint("timeout") as (port, calls):
            self.assert_blocked(self.run_worker(port, "--timeout", "1"))
            self.assertIn("/api/chat", [path for path, _ in calls])


    def test_ceiling_and_reported_token_limits_fail_without_delivering_text(self):
        for mode, flags, expected_chat in (
                ("warm", ["--max-vram-mib", "1480"], False),
                ("cold", ["--max-vram-mib", "1700", "--warmup"], False),
                ("grew", ["--max-vram-mib", "1792"], True),
                ("oversized_tokens", ["--max-tokens", "40"], True),
                ("oversized_context", ["--context", "512"], True)):
            with self.subTest(mode=mode), endpoint(mode) as (port, calls):
                response = self.run_worker(port, *flags)
                self.assertEqual(response.returncode, 2, response.stderr)
                self.assertEqual(response.stdout, "")
                self.assertNotIn(ANSWER, response.stderr)
                self.assertEqual(any(path == "/api/chat" for path, _ in calls), expected_chat)


    def test_finite_budget_checks_loaded_context_again_after_request(self):
        with endpoint("context_changed") as (port, calls):
            denied = self.run_worker(port, "--max-vram-mib", "1792")
            self.assertEqual(denied.returncode, 2, denied.stderr)
            self.assertEqual(denied.stdout, "")
            self.assertIn("yüklü bağlamı", denied.stderr)
            self.assertEqual([url for url, _ in calls],
                             ["/api/tags", "/api/ps", "/api/chat", "/api/tags", "/api/ps"])

    def run_benchmark(self, port, work, lease, *flags):
        return subprocess.run(
            [sys.executable, "-B", str(HANDOFF), "benchmark", "--model", TAG, "--model-sha256", DIGEST,
             "--directory", str(work), "--gpu-lease-dir", str(lease), "--max-vram-mib", "1700",
             "--port", str(port), *flags], input='{"message":"Özel yerel deneme."}', text=True,
            capture_output=True, timeout=8,
        )

    def test_fixed_benchmark_publishes_only_metrics_after_three_independent_calls(self):
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as lease, \
                endpoint("benchmark") as (port, calls):
            report = self.run_benchmark(port, work, lease)
            self.assertEqual(list(Path(work).iterdir()), [])
        self.assertEqual(report.returncode, 0, report.stderr)
        telemetry = json.loads(report.stdout)
        self.assertEqual(telemetry["benchmark"], "aura-tr-warm-v1")
        self.assertEqual(telemetry["exact_expected_answers"], 3)
        self.assertEqual(telemetry["model_digest"], DIGEST)
        self.assertGreaterEqual(telemetry["total_ms"], telemetry["median_request_ms"])
        self.assertEqual([x["eval_count"] for x in telemetry["cases"]], [4, 4, 4])
        self.assertEqual([x["ollama_reported_gpu_mib"] for x in telemetry["cases"]], [1536] * 3)
        self.assertNotIn("Ankara", report.stdout)
        self.assertNotIn("SICAK", report.stdout)
        self.assertNotIn("Özel", str(calls))
        self.assertEqual([p for p, _ in calls], ["/api/tags", "/api/ps", "/api/chat", "/api/tags", "/api/ps"] * 3)
        self.assertEqual(len({body["messages"][0]["content"] for path, body in calls if path == "/api/chat"}), 3)

    def test_benchmark_rejects_lost_pin_without_partial_metrics_or_retry(self):
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as lease, \
                endpoint("benchmark-repin") as (port, calls):
            self.assert_blocked(self.run_benchmark(port, work, lease))
        self.assertEqual(sum(p == "/api/chat" for p, _ in calls), 2)

    def test_benchmark_no_warmup_and_busy_shared_gpu_no_io(self):
        import fcntl
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as lease, \
                endpoint("cold") as (port, calls):
            fd = os.open(lease, os.O_RDONLY | os.O_DIRECTORY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assert_blocked(self.run_benchmark(port, work, lease))
                self.assertEqual(calls, [])
            finally:
                os.close(fd)
            self.assert_blocked(self.run_benchmark(port, work, lease))
            self.assertEqual([p for p, _ in calls], ["/api/tags", "/api/ps"])

    def test_benchmark_length_not_scored_as_success_even_for_exact_text(self):
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as lease, \
                endpoint("benchmark-length") as (port, _):
            report = self.run_benchmark(port, work, lease)
        self.assertEqual(report.returncode, 0, report.stderr)
        telemetry = json.loads(report.stdout)
        self.assertEqual(telemetry["exact_expected_answers"], 2)
        self.assertEqual(telemetry["cases"][-1]["finish_reason"], "length")


if __name__ == "__main__":
    unittest.main()
