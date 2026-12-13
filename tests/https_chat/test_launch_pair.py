"""Product entrypoint with verified archives, actual Core and a synthetic local model."""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
PAIR = os.environ.get("AURA_TEST_LAUNCH_PAIR")
COMMIT = os.environ.get("AURA_TEST_LAUNCH_PAIR_COMMIT")
MODEL = "fixture-aura:1"
REPLY = "Türkçe deneme yanıtı."
KEY = "aura-web-" + "x" * 43


class LocalModel(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, body, content_type="application/json"):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/tags":
            self.send(json.dumps({"models": [{"name": MODEL}]}).encode())
        else:
            self.send_error(404)

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show" and payload == {"model": MODEL}:
            self.send(b'{"capabilities":["completion"],"model_info":{"architecture":"fixture"}}')
        elif self.path == "/api/chat" and payload.get("model") == MODEL and payload.get("stream") is True:
            self.server.sent.append(payload["messages"][-1]["content"])
            self.send(b"".join(json.dumps(value).encode() + b"\n" for value in (
                {"message": {"content": REPLY}, "done": False},
                {"message": {"content": ""}, "done": True},
            )), "application/x-ndjson")
        else:
            self.send_error(404)


@unittest.skipUnless(PAIR and COMMIT and sys.platform == "linux" and shutil.which("openssl"),
                     "Exact pair path, commit, Linux, and OpenSSL required")
class LaunchPair(unittest.TestCase):
    def test_check_interactive_cleanup_and_reject_wrong_identity(self):
        with tempfile.TemporaryDirectory() as td, ThreadingHTTPServer(("127.0.0.1", 0), LocalModel) as server:
            server.sent = []
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 3)
            self.addCleanup(server.shutdown)
            d = Path(td)
            cert, key = d / "tls.crt", d / "tls.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                 "-out", str(cert), "-keyout", str(key)], check=True, capture_output=True,
            )
            devices, device_key_path = d / "devices.json", d / "device.key"
            devices.write_text(json.dumps({"device_sha256": [hashlib.sha256(KEY.encode()).hexdigest()]}))
            device_key_path.write_text(KEY)
            for path in (devices, device_key_path, key):
                path.chmod(0o600)
            with socket.socket() as core_sock, socket.socket() as web_sock:
                core_sock.bind(("127.0.0.1", 0))
                web_sock.bind(("127.0.0.1", 0))
                core_port, web_port = core_sock.getsockname()[1], web_sock.getsockname()[1]
            pair = Path(PAIR)
            identity = hashlib.sha256((pair / "AURA-A1-CANDIDATE.json").read_bytes()).hexdigest()
            cmd = [
                sys.executable, "-IB", str(ROOT / "core/deployment/oci/oci_a1_launch_pair.py"),
                "--directory", str(pair), "--commit", COMMIT, "--index-sha256", identity,
                "--cert", str(cert), "--tls-key", str(key), "--devices", str(devices),
                "--model", MODEL, "--ollama-port", str(server.server_port),
                "--core-port", str(core_port), "--port", str(web_port), "--timeout", "30",
            ]
            env = dict(os.environ, TMPDIR=td, AURA_CORE_HOST="0.0.0.0",
                       AURA_DEVICE_CONVERSATION_TOKEN="inherited-secret", HTTP_PROXY="http://127.0.0.1:1")

            def assert_stopped():
                self.assertEqual(list(d.glob("aura-a1-pair-*")), [])
                for port in (core_port, web_port):
                    with self.assertRaises(OSError), socket.create_connection(("127.0.0.1", port), timeout=0.5):
                        self.fail("A child listener survived")

            result = subprocess.run(cmd + ["--check", "--accept-device-key-file", str(device_key_path)],
                                    env=env, capture_output=True, timeout=50)
            self.assertEqual(result.returncode, 0, result.stderr)
            proof = json.loads(result.stdout)
            self.assertEqual(proof["url"], f"https://127.0.0.1:{web_port}/cihaz")
            timing = proof["model_acceptance"]
            self.assertTrue(0 <= timing["first_text_ms"] <= timing["total_ms"])
            self.assertEqual(len(server.sent), 1)
            self.assertIn("AURA bağlantı kontrolü", server.sent[0])
            self.assertNotIn(KEY.encode(), result.stdout + result.stderr)
            self.assertNotIn(REPLY.encode(), result.stdout + result.stderr)
            assert_stopped()

            with subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as pair_process:
                try:
                    with selectors.DefaultSelector() as selector:
                        selector.register(pair_process.stdout, selectors.EVENT_READ)
                        self.assertTrue(selector.select(timeout=45), "launch did not become ready")
                    line = pair_process.stdout.readline()
                    self.assertTrue(line, pair_process.stderr.read().decode() if not line else "")
                    self.assertEqual(json.loads(line)["model_acceptance"], "not_run")
                    pair_process.send_signal(signal.SIGTERM)
                    self.assertEqual(pair_process.wait(timeout=12), 143)
                finally:
                    if pair_process.poll() is None:
                        pair_process.terminate()
                        pair_process.wait(timeout=12)
            self.assertEqual(len(server.sent), 1, "launch without explicit acceptance must not prompt the model")
            assert_stopped()
            cmd[cmd.index(identity)] = "0" * 64
            result = subprocess.run(cmd + ["--check"], env=env, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            assert_stopped()
            server.shutdown()
            thread.join(3)
