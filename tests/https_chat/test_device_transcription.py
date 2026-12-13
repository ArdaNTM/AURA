"""Authenticated TLS relay for one explicit, bounded Turkish WAV import."""
from contextlib import closing
from hashlib import sha256
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave

ROOT = Path(__file__).resolve().parents[2]
CORE = "aura-chat-" + "c" * 43
ONE = "aura-web-" + "a" * 43
TWO = "aura-web-" + "b" * 43
STATE = "/chat/voice/transcribe-status"
WAV = "/chat/voice/transcribe"
TERMS = "X-AURA-Whisper-Terms"


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux/openssl")
class TranscriptionTLS(unittest.TestCase):
    def test_selection_bounds_and_revocation_before_reply(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as file:
            file.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            file.writeframes(b"\x01\x00" * 100)
        audio = buffer.getvalue()
        entered, release = threading.Event(), threading.Event()
        recognizer_ready = threading.Event()
        recognizer_ready.set()
        ack = threading.Event()
        observed_terms = []

        class Local(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, body, terms=False):
                self.send_response(200)
                if terms:
                    self.send_header(TERMS, "1")
                # Match the installed Core's UTF-8 JSON middleware, not just
                # bare ASGI or a generic stdlib JSON response.
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def allowed(self):
                return (self.headers.get("X-AURA-Conversation-Token") == CORE
                        and "Authorization" not in self.headers and "Origin" not in self.headers)

            def do_GET(self):
                if self.path != "/api/device/voice/transcribe-status" or not self.allowed():
                    return self.send_error(403)
                self.answer(b'{"available":true}' if recognizer_ready.is_set() else b'{"available":false}',
                            terms=ack.is_set())

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                if (self.path != "/api/device/voice/transcribe" or not self.allowed() or raw != audio
                        or self.headers.get("Content-Type") != "audio/wav"):
                    return self.send_error(403)
                terms = self.headers.get(TERMS)
                observed_terms.append(terms)
                entered.set()
                release.wait(5)
                self.answer('{"text":"Merhaba, bugün nasılsın?"}'.encode(), terms=bool(terms) and ack.is_set())

        with tempfile.TemporaryDirectory() as work, ThreadingHTTPServer(("127.0.0.1", 0), Local) as core:
            thread = threading.Thread(target=core.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 2)
            self.addCleanup(core.shutdown)
            d = Path(work)
            cert, key, credential, devices = [d / name for name in ("cert", "key", "credential", "devices")]
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                 "-out", cert, "-keyout", key], check=True, capture_output=True,
            )
            credential.write_text(CORE)
            devices.write_text(json.dumps({"version": 1, "account": "same-account", "sessions": [
                {"device": name, "digest": sha256(token.encode()).hexdigest(), "expires": int(time.time()) + 600}
                for name, token in (("laptop", ONE), ("phone", TWO))
            ]}))
            for path in (key, credential, devices):
                path.chmod(0o600)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            context = ssl.create_default_context(cafile=str(cert))
            origin = f"https://127.0.0.1:{port}"
            command = [sys.executable, "-IB", ROOT / "scripts/https_chat/gateway.py", "serve",
                       "--cert", cert, "--tls-key", key, "--devices", devices, "--core-key-file", credential,
                       "--port", str(port), "--core-port", str(core.server_port), "--device-transcription"]
            def request(method, path, body=None, headers=None):
                with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=7)) as conn:
                    conn.request(method, path, body, headers or {})
                    with conn.getresponse() as resp:
                        return resp.status, dict(resp.getheaders()), resp.read()

            def post(path, body=b"{}", token=ONE, dest=origin, kind=None, return_headers=False, terms=None):
                status, headers, data = request("POST", path, body, {
                    "Authorization": f"Bearer {token}", "Origin": dest,
                    "Content-Type": kind or ("audio/wav" if path == WAV else "application/json"),
                    **({TERMS: terms} if terms is not None else {}),
                })
                return (status, headers, data) if return_headers else (status, data)

            def wait_for_status(proc, token=ONE):
                deadline = time.monotonic() + 6
                while True:
                    try:
                        return post(STATE, token=token, return_headers=True)
                    except ConnectionRefusedError:
                        if time.monotonic() > deadline or proc.poll() is not None:
                            self.fail("gateway did not start")
                        time.sleep(.05)

            invalid = subprocess.run([*command, "--device-microphone"], capture_output=True, timeout=8)
            self.assertEqual(invalid.returncode, 2, invalid.stderr)
            # Build a small real verifier-compatible archive. The worklet can
            # only be served from this independently pinned Web bundle.
            sys.path.insert(0, str(ROOT / "core/deployment/oci"))
            self.addCleanup(sys.path.remove, str(ROOT / "core/deployment/oci"))
            from oci_a1_web_bundle import write_bundle
            stock = d / "stock.zip"
            commit = "1" * 40
            worklet = b"/* structurally valid scope-test fixture */"
            digest = write_bundle(stock, {
                "index.html": b'<link rel="manifest" href="/aura.webmanifest"><div id="root"></div>',
                "aura.webmanifest": b"{}",
                "app-icons/aura-192.png": b"icon",
                "app-icons/aura-512.png": b"icon",
                "assets/DeviceChat-test.js": b"/* test */",
                "aura-pcm-worklet.js": worklet,
            }, {"commit": commit, "node": "v24.0.0", "npm": "11.0.0", "package_lock_sha256": "2" * 64})
            command.extend(("--stock-web-bundle", stock, "--stock-web-sha256", digest, "--stock-web-commit", commit))
            invalid = subprocess.run([arg for arg in command if arg != "--device-transcription"] + ["--device-microphone"],
                                     capture_output=True, timeout=8)
            self.assertEqual(invalid.returncode, 2, invalid.stderr)

            with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                try:
                    code, headers, _ = wait_for_status(gateway)
                    self.assertEqual(code, 200)
                    self.assertNotIn("X-AURA-Device-Microphone", headers)
                    self.assertIn("microphone=()", request("GET", "/cihaz")[1]["Permissions-Policy"])
                    self.assertEqual(request("GET", "/aura-pcm-worklet.js")[0], 404)
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=6)
            command.append("--device-microphone")
            with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                try:
                    code, headers, body = wait_for_status(gateway)
                    self.assertEqual((code, json.loads(body)), (200, {"available": True}))
                    self.assertEqual(headers["X-AURA-Device-Microphone"], "1")
                    self.assertIn("microphone=()", headers["Permissions-Policy"])
                    recognizer_ready.clear()
                    code, headers, body = post(STATE, return_headers=True)
                    self.assertEqual((code, json.loads(body)), (200, {"available": False}))
                    self.assertNotIn("X-AURA-Device-Microphone", headers)
                    recognizer_ready.set()
                    for kwargs, expected in (({"token": CORE}, 401), ({"dest": "https://invalid.invalid"}, 403)):
                        code, headers, _ = post(STATE, return_headers=True, **kwargs)
                        self.assertEqual(code, expected)
                        self.assertNotIn("X-AURA-Device-Microphone", headers)
                    page = request("GET", "/cihaz")
                    self.assertEqual(page[0], 200)
                    self.assertEqual(page[1]["Permissions-Policy"], "camera=(), microphone=(self), geolocation=()")
                    self.assertIn("frame-ancestors 'none'", page[1]["Content-Security-Policy"])
                    for path in ("/", "/cihaz?alt=1", "/cihaz.webmanifest", "/assets/DeviceChat-test.js"):
                        self.assertIn("microphone=()", request("GET", path)[1]["Permissions-Policy"])
                    code, headers, body = request("GET", "/aura-pcm-worklet.js")
                    self.assertEqual((code, body), (200, worklet))
                    self.assertEqual(headers["Content-Type"], "text/javascript; charset=utf-8")
                    self.assertIn("microphone=()", headers["Permissions-Policy"])
                    self.assertEqual(post(WAV, audio, token=CORE)[0], 401)
                    self.assertEqual(post(WAV, audio, dest="https://invalid.invalid")[0], 403)
                    self.assertEqual(post(WAV, audio, kind="application/json")[0], 415)
                    self.assertEqual(post(WAV, b"\x00" * 45)[0], 413)
                    self.assertFalse(entered.is_set())
                    release.set()
                    result = post(WAV, audio)
                    self.assertEqual((result[0], json.loads(result[1])), (200, {"text": "Merhaba, bugün nasılsın?"}))
                    self.assertIsNone(observed_terms[-1])
                    wire = "İğdır,AURA".encode().hex()
                    self.assertNotIn(TERMS, post(STATE, return_headers=True)[1])
                    self.assertEqual(post(WAV, audio, terms=wire)[0], 503, "an older Core cannot silently ignore the glossary")
                    ack.set()
                    self.assertEqual(post(STATE, return_headers=True)[1][TERMS], "1")
                    self.assertEqual(post(STATE, terms=wire)[0], 422)
                    self.assertEqual(post(WAV, audio, terms="not-hex")[0], 422)
                    self.assertEqual(post(WAV, audio, terms=wire, token=CORE)[0], 401)
                    self.assertEqual(post(WAV, audio, terms=wire, return_headers=True)[1][TERMS], "1")
                    self.assertEqual(observed_terms, [None, wire, wire])
                    self.assertNotIn(TERMS, post(WAV, audio, return_headers=True)[1])
                    self.assertIsNone(observed_terms[-1])
                    entered.clear()
                    release.clear()
                    outcome = []
                    reader = threading.Thread(target=lambda: outcome.append(post(WAV, audio)))
                    reader.start()
                    try:
                        self.assertTrue(entered.wait(5))
                        self.assertEqual(post(WAV, audio, token=TWO)[0], 429)
                        self.assertEqual(post("/chat/device-sessions/revoke-current")[0], 200)
                    finally:
                        release.set()
                        reader.join(7)
                    self.assertEqual(len(outcome), 1)
                    self.assertEqual(outcome[0][0], 401)
                    self.assertNotIn(b"Merhaba", outcome[0][1])
                    self.assertEqual(post(STATE, token=TWO)[0], 200)
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=6)
