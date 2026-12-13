from contextlib import closing
import hashlib
import http.client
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
DROP = """
import importlib.util
import sys
filename, drop = sys.argv[1:3]
spec = importlib.util.spec_from_file_location("exchange", filename)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
if drop == "before":
    module.Exchange.do_POST = lambda handler: None
else:
    respond = module.Exchange.respond
    def drop_after(handler, code, *args):
        if handler.command != "POST" or code != 200:
            return respond(handler, code, *args)
        handler.close_connection = True
    module.Exchange.respond = drop_after
sys.argv = [filename, *sys.argv[3:]]
sys.exit(module.main())
"""


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux and OpenSSL")
class LocalHttpsWorker(unittest.TestCase):
    def profile(self, root, *, drop=None):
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
        daemon = self.offer(root, key, cert, args, drop=drop)
        return key, wrong_key, cert, cert_sha, request_sha, args, daemon

    def offer(self, root, key, cert, args, *, drop=None, recover=None):
        prefix = [SCRIPT] if drop is None else ["-c", DROP, SCRIPT, drop]
        extra = ["--recover-result-sha256", recover] if recover else []
        daemon = subprocess.Popen([sys.executable, "-IB", *prefix, "offer", "--directory", root / "controller",
                                   "--channel-key-file", key, "--cert", cert, "--tls-key", root / "tls.key",
                                   "--offer-seconds", "20", *args, *extra], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.close_server, daemon)
        with selectors.DefaultSelector() as selector:
            selector.register(daemon.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(timeout=5))
        status = "local_https_result_only_ready" if recover else "local_https_offer_ready"
        self.assertEqual(json.loads(daemon.stdout.readline()),
                         {"status": status, "port": int(args[args.index("--channel-port") + 1])})
        return daemon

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

    def test_return_existing_result_over_tls_without_repeating_inference(self):
        for drop in ("before", "after"):
            with self.subTest(drop=drop), tempfile.TemporaryDirectory() as name, endpoint("warm") as (port, calls):
                p = Path(name)
                key, recovery_key, cert, cert_sha, _, args, daemon = self.profile(p, drop=drop)
                worker = self.invoke(p / "worker", key, cert, cert_sha, port, args)
                self.assertEqual(worker.returncode, 2, worker.stderr)
                self.assertEqual(worker.stdout, "")
                self.close_server(daemon)
                result = p / "worker" / "result.json"
                expected = hashlib.sha256(result.read_bytes()).hexdigest()
                controller = p / "controller" / "result.json"
                self.assertEqual(controller.exists(), drop == "after")
                prior = controller.stat().st_ino if controller.exists() else None
                if prior is not None:
                    refused = subprocess.run(
                        [sys.executable, "-IB", SCRIPT, "offer", "--directory", p / "controller",
                         "--channel-key-file", recovery_key, "--cert", cert, "--tls-key", p / "tls.key",
                         *args, "--recover-result-sha256", "e" * 64], capture_output=True, timeout=5,
                    )
                    self.assertEqual(refused.returncode, 2)
                    self.assertEqual(refused.stdout, b"")
                    self.assertEqual(controller.stat().st_ino, prior)
                recovery = self.offer(p, recovery_key, cert, args, recover=expected)
                remote_port = int(args[args.index("--channel-port") + 1])
                with closing(http.client.HTTPSConnection("127.0.0.1", remote_port,
                        context=ssl.create_default_context(cafile=str(cert)), timeout=3)) as client:
                    client.request("GET", "/v1/job", headers={"Authorization": "Bearer " + recovery_key.read_text().strip()})
                    response = client.getresponse()
                    self.assertEqual(response.status, 404)
                    self.assertNotIn(MESSAGE.encode(), response.read())
                wrong = self.invoke(p / "worker", recovery_key, cert, cert_sha, port,
                                    [*args, "--return-result-sha256", "e" * 64])
                self.assertEqual(wrong.returncode, 2)
                recovered = self.invoke(p / "worker", recovery_key, cert, cert_sha, port,
                                        [*args, "--return-result-sha256", expected])
                self.assertEqual(recovered.returncode, 0, recovered.stderr)
                server_out, server_err = recovery.communicate(timeout=5)
                self.assertEqual(recovery.returncode, 0, server_err)
                self.assertEqual(json.loads(recovered.stdout)["result_sha256"], expected)
                self.assertEqual(json.loads(server_out)["result_sha256"], expected)
                self.assertEqual(controller.read_bytes(), result.read_bytes())
                if prior is not None:
                    self.assertEqual(controller.stat().st_ino, prior)
                self.assertEqual([path for path, _ in calls],
                                 ["/api/tags", "/api/ps", "/api/chat", "/api/tags", "/api/ps"])
