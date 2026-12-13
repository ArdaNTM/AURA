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


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux/openssl")
class TranscriptionTLS(unittest.TestCase):
    def test_selection_bounds_and_revocation_before_reply(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as file:
            file.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            file.writeframes(b"\x01\x00" * 100)
        audio = buffer.getvalue()
        entered, release = threading.Event(), threading.Event()

        class Local(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, body):
                self.send_response(200)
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
                self.answer(b'{"available":true}')

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                if (self.path != "/api/device/voice/transcribe" or not self.allowed() or raw != audio
                        or self.headers.get("Content-Type") != "audio/wav"):
                    return self.send_error(403)
                entered.set()
                release.wait(5)
                self.answer('{"text":"Merhaba, bugün nasılsın?"}'.encode())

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
            with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                def post(path, body=b"{}", token=ONE, dest=origin, kind=None):
                    with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=7)) as conn:
                        conn.request("POST", path, body, {
                            "Authorization": f"Bearer {token}", "Origin": dest,
                            "Content-Type": kind or ("audio/wav" if path == WAV else "application/json"),
                        })
                        with conn.getresponse() as resp:
                            return resp.status, resp.read()
                try:
                    deadline = time.monotonic() + 6
                    while True:
                        try:
                            result = post(STATE)
                            break
                        except ConnectionRefusedError:
                            if time.monotonic() > deadline or gateway.poll() is not None:
                                self.fail("gateway did not start")
                            time.sleep(.05)
                    self.assertEqual((result[0], json.loads(result[1])), (200, {"available": True}))
                    self.assertEqual(post(WAV, audio, token=CORE)[0], 401)
                    self.assertEqual(post(WAV, audio, dest="https://invalid.invalid")[0], 403)
                    self.assertEqual(post(WAV, audio, kind="application/json")[0], 415)
                    self.assertEqual(post(WAV, b"\x00" * 45)[0], 413)
                    self.assertFalse(entered.is_set())
                    release.set()
                    result = post(WAV, audio)
                    self.assertEqual((result[0], json.loads(result[1])), (200, {"text": "Merhaba, bugün nasılsın?"}))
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
