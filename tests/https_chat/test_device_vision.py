"""Authenticated TLS relay for a locally selected PNG with no embedded metadata."""
from contextlib import closing
from hashlib import sha256
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "https_chat"))
from gateway import canonical_vision_png
sys.path.insert(0, str(ROOT / "core" / "deployment" / "oci"))
from oci_a1_web_bundle import write_bundle

CORE = "aura-chat-" + "c" * 43
ONE = "aura-web-" + "a" * 43
TWO = "aura-web-" + "b" * 43
STATUS, VISION = "/chat/vision/status", "/chat/vision/describe"
PNG = b"\x89PNG\r\n\x1a\n"


def chunk(kind, raw):
    return struct.pack(">I", len(raw)) + kind + raw + struct.pack(">I", zlib.crc32(kind + raw))


def picture(*, note=None, width=5, height=2, pixels=None, animation=False):
    if pixels is None:
        pixels = zlib.compress((b"\x00" + b"\x01\x02\x03" * min(width, 10)) * min(height, 10))
    return (PNG + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + (chunk(b"tEXt", b"Comment\x00" + note) if note is not None else b"")
            + (chunk(b"acTL", b"12345678") if animation else b"")
            + chunk(b"IDAT", pixels) + chunk(b"IEND", b""))


class PNGContracts(unittest.TestCase):
    def test_strips_metadata_without_changing_raster(self):
        self.assertEqual(canonical_vision_png(picture(note=b"Private test note")), picture())

    def test_rejects_malformed_oversized_animated_or_trailing_raster(self):
        for raw in (b"", PNG, picture()[:-1], picture() + b"extra", picture(animation=True),
                    picture(width=1025), picture(pixels=zlib.compress(b"\x00" * 5_000_000)),
                    picture(pixels=zlib.compress((b"\x05" + bytes(15)) * 2)),
                    picture(pixels=zlib.compress(bytes(32)) + zlib.compress(b"private"))):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                canonical_vision_png(raw)


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux/openssl")
class VisionTLS(unittest.TestCase):
    def test_only_live_scoped_device_can_send_selected_normalized_picture(self):
        received = []
        sent, release = threading.Event(), threading.Event()

        class Local(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                if (self.headers.get("X-AURA-Conversation-Token") != CORE
                        or "Authorization" in self.headers or "Origin" in self.headers):
                    return self.send_error(403)
                if self.path == "/api/device/vision/status" and raw == b"{}":
                    payload = {"available": True}
                elif self.path == "/api/device/vision" and self.headers.get("Content-Type") == "image/png":
                    received.append(raw)
                    sent.set()
                    release.wait(5)
                    payload = {"description": "Görüntüde bir ürün var."}
                else:
                    return self.send_error(422)
                data = json.dumps(payload, ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        with tempfile.TemporaryDirectory() as work, ThreadingHTTPServer(("127.0.0.1", 0), Local) as core:
            thread = threading.Thread(target=core.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 2)
            self.addCleanup(core.shutdown)
            d = Path(work)
            cert, key, credential, devices = [d / name for name in ("cert", "key", "credential", "devices")]
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                            "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                            "-out", cert, "-keyout", key], check=True, capture_output=True)
            credential.write_text(CORE)
            records = [{"device": name, "digest": sha256(token.encode()).hexdigest(), "expires": int(time.time()) + 600}
                       for name, token in (("laptop", ONE), ("phone", TWO))]
            def registry(sessions):
                temp = d / "registry.tmp"
                temp.write_text(json.dumps({"version": 1, "account": "same-account", "sessions": sessions}))
                temp.chmod(0o600)
                temp.replace(devices)
            registry(records)
            for path in (key, credential):
                path.chmod(0o600)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            context = ssl.create_default_context(cafile=str(cert))
            origin = f"https://127.0.0.1:{port}"
            command = [sys.executable, "-IB", ROOT / "scripts/https_chat/gateway.py", "serve",
                       "--cert", cert, "--tls-key", key, "--devices", devices, "--core-key-file", credential,
                       "--port", str(port), "--core-port", str(core.server_port), "--device-vision"]
            self.assertEqual(subprocess.run(command, capture_output=True, timeout=5).returncode, 2)
            stock, commit = d / "stock.zip", "1" * 40
            digest = write_bundle(stock, {
                "index.html": b'<link rel="manifest" href="/aura.webmanifest"><div id="root"></div>',
                "aura.webmanifest": b"{}", "app-icons/aura-192.png": b"icon", "app-icons/aura-512.png": b"icon",
                "assets/DeviceChat-test.js": b"/* test */",
            }, {"commit": commit, "node": "v24.0.0", "npm": "11.0.0", "package_lock_sha256": "2" * 64})
            command.extend(("--stock-web-bundle", stock, "--stock-web-sha256", digest, "--stock-web-commit", commit))

            def post(path, body=b"{}", token=ONE, dest=origin, kind=None):
                headers = {"Authorization": f"Bearer {token}", "Origin": dest,
                           "Content-Type": kind or ("image/png" if path == VISION else "application/json")}
                with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=7)) as conn:
                    conn.request("POST", path, body, headers)
                    with conn.getresponse() as resp:
                        return resp.status, resp.read()

            with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                try:
                    deadline = time.monotonic() + 6
                    while True:
                        try:
                            self.assertEqual(post(STATUS), (200, b'{"available": true}'))
                            break
                        except ConnectionRefusedError:
                            self.assertLess(time.monotonic(), deadline)
                            self.assertIsNone(gateway.poll())
                            time.sleep(.05)
                    self.assertEqual(post(VISION, picture(), token="wrong")[0], 401)
                    self.assertEqual(post(VISION, picture(), dest="https://elsewhere.test")[0], 403)
                    self.assertEqual(post(VISION, picture(), kind="image/jpeg")[0], 415)
                    self.assertEqual(post(VISION, picture(width=1025))[0], 422)
                    self.assertEqual(received, [])
                    outcome = []
                    worker = threading.Thread(target=lambda: outcome.append(post(VISION, picture(note=b"Not forwarded"))))
                    worker.start()
                    try:
                        self.assertTrue(sent.wait(3))
                        self.assertEqual(post(VISION, picture(), token=TWO)[0], 429)
                        registry(records[1:])
                    finally:
                        release.set()
                        worker.join(7)
                    self.assertEqual([status for status, _ in outcome], [401])
                    self.assertEqual(received, [picture()])
                    self.assertEqual(post(VISION, picture(), token=TWO)[0], 200)
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=6)
