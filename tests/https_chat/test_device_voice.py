"""Authenticated TLS voice route and isolation from other v1 device sessions."""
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
CORE_KEY = "aura-chat-" + "c" * 43
ONE = "aura-web-" + "a" * 43
TWO = "aura-web-" + "b" * 43
REPLY = "Türkiye'nin başkenti Ankara'dır."
EARLY = "İlk sınama için güvenli yerel yanıt."


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux/openssl")
class VoiceTLS(unittest.TestCase):
    def test_device_reply_is_not_spoken_for_other_device_or_after_revocation(self):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as file:
            file.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
            file.writeframes(b"\x01\x00" * 100)
        wav = buffer.getvalue()
        entered, release = threading.Event(), threading.Event()
        early_release = threading.Event()

        class Core(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, body, kind):
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def allowed(self):
                return (self.headers.get("X-AURA-Conversation-Token") == CORE_KEY
                        and "Authorization" not in self.headers and "Origin" not in self.headers)

            def do_GET(self):
                if self.path != "/api/device/voice/status" or not self.allowed():
                    return self.send_error(403)
                self.answer(b'{"available":true}', "application/json")

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if not self.allowed():
                    return self.send_error(403)
                if self.path == "/api/device/conversation":
                    if body.get("reply_style") == "voice_short":
                        first = EARLY
                        self.send_response(200)
                        self.send_header("Content-Type", "application/x-ndjson")
                        self.end_headers()
                        self.wfile.write(json.dumps({"delta": first + " İ"}).encode() + b"\n")
                        self.wfile.flush()
                        if early_release.wait(5):
                            if body.get("message") == "Eksik söz":
                                self.wfile.write(b'{"error":"response_truncated"}\n')
                            else:
                                self.wfile.write(b'{"delta":"kinci cumle."}\n{"done":true}\n')
                        return
                    frames = b"".join(json.dumps(obj).encode() + b"\n" for obj in
                                      ({"delta": REPLY[:5]}, {"delta": REPLY[5:]}, {"done": True}))
                    return self.answer(frames, "application/x-ndjson")
                if self.path == "/api/device/voice/synthesize" and body.get("text") in {REPLY, EARLY}:
                    entered.set()
                    release.wait(5)
                    return self.answer(wav, "audio/wav")
                return self.send_error(403)

        with tempfile.TemporaryDirectory() as work, ThreadingHTTPServer(("127.0.0.1", 0), Core) as core:
            thread = threading.Thread(target=core.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 2)
            self.addCleanup(core.shutdown)
            d = Path(work)
            cert, key = d / "tls.crt", d / "tls.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                 "-out", cert, "-keyout", key], check=True, capture_output=True,
            )
            core_key, devices = d / "core-key", d / "devices"
            core_key.write_text(CORE_KEY)
            for path in (core_key, key):
                path.chmod(0o600)
            devices.write_text(json.dumps({"version": 1, "account": "same-account", "sessions": [
                {"device": name, "digest": sha256(token.encode()).hexdigest(), "expires": int(time.time()) + 600}
                for name, token in (("laptop", ONE), ("phone", TWO))
            ]}))
            devices.chmod(0o600)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            context = ssl.create_default_context(cafile=str(cert))
            origin = f"https://127.0.0.1:{port}"
            command = [sys.executable, "-IB", str(ROOT / "scripts/https_chat/gateway.py"), "serve",
                       "--cert", cert, "--tls-key", key, "--devices", devices,
                       "--core-key-file", core_key, "--port", str(port),
                       "--core-port", str(core.server_port), "--device-voice"]
            # This fixture has no Web assets to authorize, but runs the
            # actual TLS Handler with the same paired voice transport flags.
            fixture = (
                "import importlib.util,sys;"
                "s=importlib.util.spec_from_file_location('gateway',sys.argv[1]);"
                "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
                "m.load_stock=lambda *a,**k:{};"
                "sys.argv=sys.argv[1:];sys.exit(m.main())"
            )
            command = [sys.executable, "-IB", "-c", fixture, *command[2:],
                       "--device-microphone", "--device-transcription", "--stock-web-bundle", cert,
                       "--stock-web-commit", "a" * 40, "--stock-web-sha256", "a" * 64]
            with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                def post(path, body, token=ONE, dest=origin, accept="application/json"):
                    with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=7)) as conn:
                        conn.request("POST", path, json.dumps(body), {
                            "Authorization": f"Bearer {token}", "Origin": dest, "Accept": accept,
                            "Content-Type": "application/json",
                        })
                        with conn.getresponse() as r:
                            return r.status, r.getheader("Content-Type"), r.read()
                try:
                    deadline = time.monotonic() + 6
                    while True:
                        try:
                            result = post("/chat/voice/status", {})
                            break
                        except ConnectionRefusedError:
                            if time.monotonic() > deadline or gateway.poll() is not None:
                                self.fail("gateway did not start")
                            time.sleep(.05)
                    self.assertEqual((result[0], json.loads(result[2])), (200, {"available": True}))
                    self.assertEqual(post("/chat/voice/status", {}, token=CORE_KEY)[0], 401)
                    self.assertEqual(post("/chat/voice/status", {}, dest="https://invalid.invalid")[0], 403)
                    self.assertEqual(post("/chat/voice/synthesize", {"text": REPLY})[0], 409)
                    self.assertFalse(entered.is_set())
                    # Hold the reply completion upstream and verify that
                    # the exact early sentence synthesizes before terminal.
                    with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=7)) as conn:
                        conn.request("POST", "/chat/reply", json.dumps({
                            "message": "Erken söz", "reply_style": "voice_short", "speak_early": True,
                        }), {"Authorization": f"Bearer {ONE}", "Origin": origin,
                            "Accept": "application/x-ndjson", "Content-Type": "application/json"})
                        with conn.getresponse() as r:
                            self.assertEqual(r.status, 200)
                            self.assertIn("delta", json.loads(r.readline()))
                            self.assertEqual(json.loads(r.readline()), {"speech": EARLY})
                            self.assertFalse(early_release.is_set())
                            self.assertEqual(post("/chat/voice/synthesize", {"text": EARLY}, token=TWO)[0], 409)
                            self.assertEqual(post("/chat/voice/synthesize", {"text": "İkinci cumle."})[0], 409)
                            release.set()
                            self.assertEqual(post("/chat/voice/synthesize", {"text": EARLY}), (200, "audio/wav", wav))
                            early_release.set()
                            self.assertIn("delta", json.loads(r.readline()))
                            self.assertEqual(json.loads(r.readline()), {"speech": "İkinci cumle."})
                            self.assertEqual(json.loads(r.readline()), {"done": True})
                    entered.clear()
                    release.clear()
                    status, _, incomplete = post("/chat/reply", {
                        "message": "Eksik söz", "reply_style": "voice_short", "speak_early": True,
                    }, accept="application/x-ndjson")
                    self.assertEqual(status, 200)
                    self.assertEqual(json.loads(incomplete.splitlines()[-1]), {"error": "response_truncated"})
                    self.assertEqual(post("/chat/voice/synthesize", {"text": EARLY})[0], 409)
                    status, _, text = post("/chat/reply", {"message": "Deneme"}, accept="application/x-ndjson")
                    self.assertEqual(status, 200)
                    self.assertIn(b'"done":true', text)
                    self.assertEqual(post("/chat/voice/synthesize", {"text": REPLY}, token=TWO)[0], 409)
                    self.assertEqual(post("/chat/voice/synthesize", {"text": REPLY + " Ek."})[0], 409)
                    self.assertFalse(entered.is_set())
                    release.set()
                    self.assertEqual(post("/chat/voice/synthesize", {"text": REPLY}), (200, "audio/wav", wav))
                    entered.clear()
                    release.clear()
                    outcome = []
                    reader = threading.Thread(target=lambda: outcome.append(post("/chat/voice/synthesize", {"text": REPLY})))
                    reader.start()
                    try:
                        self.assertTrue(entered.wait(5))
                        self.assertEqual(post("/chat/device-sessions/revoke-current", {})[0], 200)
                    finally:
                        release.set()
                        reader.join(7)
                    self.assertEqual(len(outcome), 1)
                    self.assertEqual(outcome[0][0], 401)
                    self.assertNotEqual(outcome[0][2], wav)
                    self.assertEqual(post("/chat/voice/status", {}, token=TWO)[0], 200)
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=6)
