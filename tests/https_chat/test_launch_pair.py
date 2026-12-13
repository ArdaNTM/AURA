"""Product entrypoint with verified archives, actual Core and a synthetic local model."""
from contextlib import closing
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import selectors
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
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
            prompt = payload["messages"][-1]["content"]
            self.server.sent.append(prompt)
            override = getattr(self.server, "reply_override", None)
            reply = override(prompt) if override is not None else REPLY
            self.send(b"".join(json.dumps(value).encode() + b"\n" for value in (
                {"message": {"content": reply[:2]}, "done": False},
                {"message": {"content": reply[2:]}, "done": False},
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
            # Stage the managed user unit without loading it into systemd.
            # Exercise the exact literal ExecStart instead.
            install_cli = [sys.executable, "-IB", str(ROOT / "core/deployment/oci/oci_a1_install_pair.py")]
            prefix = d / "installed"
            location = ["--prefix", str(prefix), "--index-sha256", identity]
            install = subprocess.run(
                [*install_cli, "install", *location, "--directory", str(pair), "--commit", COMMIT],
                env=env, capture_output=True, timeout=20,
            )
            self.assertEqual(install.returncode, 0, install.stderr)
            devices.write_text(json.dumps({"version": 1, "account": "aura-unit-fixture", "sessions": [{
                "device": "browser", "digest": hashlib.sha256(KEY.encode()).hexdigest(),
                "expires": int(time.time()) + 3600,
            }]}))
            script = d / "aura-paired.service"
            stage = [*install_cli, "stage-unit", *location, "--target", str(script), *cmd[9:]]
            result = subprocess.run(stage, env=env, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["status"], "user_service_staged_not_installed_or_started")
            self.assertEqual(script.stat().st_mode & 0o777, 0o600)
            unit = script.read_bytes()
            self.assertNotIn(KEY.encode(), unit)
            self.assertNotIn(b"PRIVATE KEY", unit)
            self.assertNotIn(b"--accept-device-key-file", unit)
            self.assertIn(b"RestartPreventExitStatus=2", unit)
            self.assertIn(b"[Install]\nWantedBy=default.target", unit)
            self.assertEqual(subprocess.run(stage, env=env, capture_output=True, timeout=20).returncode, 2)
            self.assertEqual(script.read_bytes(), unit)
            self.assertEqual(len(server.sent), 1)
            assert_stopped()
            # A useful runtime rehearsal must leave the selector and staged
            # unit byte-for-byte unchanged, including on failed acceptance.
            active_path = prefix / "active.json"
            original = active_path.read_bytes()
            rehearsal = [*install_cli, "check-release", *location, "--commit", COMMIT,
                         "--expect-active", identity, *cmd[9:],
                         "--accept-device-key-file", str(device_key_path)]
            stale = rehearsal.copy()
            stale[stale.index("--expect-active") + 1] = "0" * 64
            self.assertEqual(subprocess.run(stale, env=env, capture_output=True, timeout=20).returncode, 2)
            self.assertEqual(len(server.sent), 1)
            result = subprocess.run(rehearsal, env=env, capture_output=True, timeout=50)
            self.assertEqual(result.returncode, 0, result.stderr)
            check, receipt = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertIn("total_ms", check["model_acceptance"])
            self.assertEqual(receipt["status"], "local_model_check_passed_selection_unchanged")
            self.assertEqual(receipt["index_sha256"], identity)
            self.assertEqual(active_path.read_bytes(), original)
            self.assertEqual(script.read_bytes(), unit)
            self.assertNotIn(KEY.encode(), result.stdout + result.stderr)
            assert_stopped()
            result = subprocess.run(rehearsal + ["--require-turkish-answer"], env=env,
                                    capture_output=True, timeout=50)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b"")
            self.assertIn("Türkçe kısa yanıt".encode(), result.stderr)
            self.assertEqual(active_path.read_bytes(), original)
            self.assertEqual(script.read_bytes(), unit)
            self.assertEqual(len(server.sent), 3)
            assert_stopped()
            if analyzer := shutil.which("systemd-analyze"):
                result = subprocess.run([analyzer, "--user", "verify", str(script)], env={**env, "XDG_RUNTIME_DIR": td},
                                        capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
            exec_start = next(line.split("=", 1)[1].split()
                              for line in unit.decode().splitlines() if line.startswith("ExecStart="))
            with subprocess.Popen(exec_start, env=env, cwd=prefix, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE) as pair_process:
                try:
                    with selectors.DefaultSelector() as selector:
                        selector.register(pair_process.stdout, selectors.EVENT_READ)
                        self.assertTrue(selector.select(timeout=45), "staged ExecStart did not become ready")
                    line = pair_process.stdout.readline()
                    self.assertTrue(line, pair_process.stderr.read().decode() if not line else "")
                    self.assertEqual(json.loads(line)["model_acceptance"], "not_run")
                    context = ssl.create_default_context(cafile=str(cert))
                    with closing(http.client.HTTPSConnection("127.0.0.1", web_port, context=context, timeout=6)) as connection:
                        connection.request("POST", "/chat/reply", json.dumps({"message": "Staged ExecStart testi"}),
                                           {"Content-Type": "application/json", "Accept": "application/x-ndjson",
                                            "Origin": f"https://127.0.0.1:{web_port}", "Authorization": "Bearer " + KEY})
                        with connection.getresponse() as response:
                            self.assertEqual(response.status, 200)
                            frames = [json.loads(part) for part in response.read().splitlines()]
                    self.assertEqual(frames[-1], {"done": True})
                    self.assertEqual("".join(part.get("delta", "") for part in frames), REPLY)
                    if process_table := shutil.which("ps"):
                        children = subprocess.check_output(
                            [process_table, "--no-headers", "-o", "pid=", "--ppid", str(pair_process.pid)],
                            timeout=5,
                        )
                        child_pids = [int(pid) for pid in children.split()]
                        self.assertEqual(len(child_pids), 2)
                        os.kill(child_pids[-1], signal.SIGTERM)
                        self.assertEqual(pair_process.wait(timeout=12), 1)
                    else:
                        pair_process.terminate()
                        self.assertEqual(pair_process.wait(timeout=12), 143)
                finally:
                    if pair_process.poll() is None:
                        pair_process.terminate()
                        pair_process.wait(timeout=12)
            self.assertEqual(server.sent[-1], "Staged ExecStart testi")
            self.assertEqual(len(server.sent), 4)
            assert_stopped()
            # Simulate the already-tested product selector changing after a
            # unit was generated; the stale unit cannot choose a new release.
            account_state = prefix / "active.json"
            previous_active = account_state.read_bytes()
            selected = json.loads(previous_active)
            selected["index_sha256"] = "0" * 64
            account_state.write_text(json.dumps(selected))
            result = subprocess.run(exec_start, env=env, capture_output=True, timeout=12)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(len(server.sent), 4)
            assert_stopped()

            # A complete, nonempty NDJSON response or a prompt echo is not
            # enough for the opt-in Turkish check. The default flow above passed.
            strict = [*cmd, "--check", "--require-turkish-answer"]
            result = subprocess.run(strict, env=env, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(len(server.sent), 4)
            strict.extend(("--accept-device-key-file", str(device_key_path)))
            for answer in (lambda _: "İstanbul", lambda prompt: prompt):
                server.reply_override = answer
                result = subprocess.run(strict, env=env, capture_output=True, timeout=50)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("Türkçe kısa yanıt kontrolünü".encode(), result.stderr)
                self.assertNotIn(server.sent[-1].encode(), result.stderr + result.stdout)
                self.assertNotIn("İstanbul".encode(), result.stderr + result.stdout)
                assert_stopped()
            server.reply_override = lambda _: " Ankara. "
            account_state.write_bytes(previous_active)
            result = subprocess.run(
                [*install_cli, "start", *location, *cmd[9:], "--check", "--require-turkish-answer",
                 "--accept-device-key-file", str(device_key_path)],
                env=env, capture_output=True, timeout=50,
            )
            self.assertEqual(account_state.read_bytes(), previous_active)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["model_acceptance"]["turkish_short_answer"], "passed")
            self.assertNotIn(b"Ankara", result.stdout + result.stderr)
            self.assertNotIn(KEY.encode(), result.stdout + result.stderr)
            assert_stopped()

            cmd[cmd.index(identity)] = "0" * 64
            result = subprocess.run(cmd + ["--check"], env=env, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            assert_stopped()
            server.shutdown()
            thread.join(3)
