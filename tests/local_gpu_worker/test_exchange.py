import hashlib
import json
from pathlib import Path
import selectors
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import unittest

from test_worker import ANSWER, DIGEST, TAG, endpoint

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
SCRIPT = SCRIPTS / "local_gpu_exchange.py"
HANDOFF = SCRIPTS / "local_gpu_handoff.py"
MESSAGE = '{"message":"Bu sabit Türkçe GPU aktarım testi."}'
TOKEN = "aura-gpu-" + "x" * 43


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux and OpenSSL")
class LocalHttpsWorker(unittest.TestCase):
    def profile(self, root):
        for name in ("controller", "worker", "reject"):
            (root / name).mkdir(mode=0o700)
        key = root / "channel-key"
        key.write_text(TOKEN + "\n", encoding="ascii")
        key.chmod(0o600)
        wrong_key = root / "other-key"
        wrong_key.write_text("aura-gpu-" + "y" * 43 + "\n", encoding="ascii")
        wrong_key.chmod(0o600)
        cert, tls_key = root / "tls.crt", root / "tls.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=fixture", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-out", cert, "-keyout", tls_key], check=True, capture_output=True)
        tls_key.chmod(0o600)
        cert_sha = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        prep = subprocess.run([sys.executable, "-B", HANDOFF, "prepare", "--directory", root / "controller"],
                              input=MESSAGE, text=True, capture_output=True, check=True, timeout=5)
        request_sha = json.loads(prep.stdout)["request_sha256"]
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        args = ["--model", TAG, "--model-sha256", DIGEST, "--request-sha256", request_sha,
                "--channel-port", str(port)]
        daemon = subprocess.Popen([sys.executable, "-IB", SCRIPT, "offer", "--directory", root / "controller",
                                   "--channel-key-file", key, "--cert", cert, "--tls-key", tls_key,
                                   "--offer-seconds", "20", *args], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.close_server, daemon)
        with selectors.DefaultSelector() as selector:
            selector.register(daemon.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=5))
        self.assertEqual(json.loads(daemon.stdout.readline()), {"status": "local_https_offer_ready", "port": port})
        return key, wrong_key, cert, cert_sha, request_sha, args, daemon

    @staticmethod
    def close_server(daemon):
        if daemon.poll() is None:
            daemon.terminate()
        daemon.communicate(timeout=5)

    def invoke(self, directory, key, cert, cert_sha, ollama_port, args):
        return subprocess.run([sys.executable, "-IB", SCRIPT, "pull", "--directory", directory,
                               "--channel-key-file", key, "--trust-ca", cert, "--server-cert-sha256", cert_sha,
                               "--port", str(ollama_port), "--timeout", "8", *args],
                              capture_output=True, text=True, timeout=12)

    def test_exact_tls_offer_real_worker_cli_and_authenticated_result_no_replay(self):
        with tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
            p = Path(name)
            key, wrong_key, cert, cert_sha, _, args, daemon = self.profile(p)
            for credential, pin in ((key, "e" * 64), (wrong_key, cert_sha)):
                failed = self.invoke(p / "reject", credential, cert, pin, port, args)
                self.assertEqual(failed.returncode, 2, failed.stderr)
                self.assertEqual(list((p / "reject").iterdir()), [])
                self.assertEqual(calls, [])
            worker = self.invoke(p / "worker", key, cert, cert_sha, port, args)
            self.assertEqual(worker.returncode, 0, worker.stderr)
            server_out, server_err = daemon.communicate(timeout=5)
            self.assertEqual(daemon.returncode, 0, server_err)
            one = json.loads(worker.stdout)
            self.assertEqual(json.loads(server_out)["result_sha256"], one["result_sha256"])
            self.assertEqual(one["status"], "worker_result_delivered")
            self.assertEqual([path for path, _ in calls], ["/api/tags", "/api/ps", "/api/chat", "/api/tags", "/api/ps"])
            controller = (p / "controller" / "result.json").read_bytes()
            self.assertEqual(controller, (p / "worker" / "result.json").read_bytes())
            self.assertEqual(hashlib.sha256(controller).hexdigest(), one["result_sha256"])
            self.assertEqual((p / "controller" / "result.json").stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(controller)["reply"]["text"], ANSWER)
            self.assertNotIn(TOKEN, worker.stdout + worker.stderr + server_out + server_err)
            self.assertNotIn(ANSWER, worker.stdout + worker.stderr + server_out + server_err)
            self.assertEqual(self.invoke(p / "worker", key, cert, cert_sha, port, args).returncode, 2)
            self.assertEqual(len(calls), 5)

    def test_unapproved_digest_and_cpu_do_not_send_user_prompt(self):
        for mismatch in (True, False):
            with self.subTest(mismatch=mismatch), tempfile.TemporaryDirectory() as name, endpoint("cpu") as (port, calls):
                p = Path(name)
                key, _, cert, cert_sha, sha, args, daemon = self.profile(p)
                approved = list(args)
                if mismatch:
                    args = ["e" * 64 if item == sha else item for item in args]
                proc = self.invoke(p / "worker", key, cert, cert_sha, port, args)
                self.assertEqual(proc.returncode, 2, proc.stderr)
                self.assertEqual(proc.stdout, "")
                self.assertEqual([name for name, _ in calls], [] if mismatch else ["/api/tags", "/api/ps"])
                self.assertFalse((p / "controller" / "result.json").exists())
                self.assertFalse((p / "worker" / "result.json").exists())
                # Once the authenticated channel handed out its one request,
                # a second clean worker cannot trigger another inference.
                replay = self.invoke(p / "reject", key, cert, cert_sha, port, approved)
                self.assertEqual(replay.returncode, 2, replay.stderr)
                self.assertEqual(list((p / "reject").iterdir()), [])
                self.assertNotIn("/api/chat", [name for name, _ in calls])
                self.close_server(daemon)
