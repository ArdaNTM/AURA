"""Private ingress policy without mutating network configuration."""
from email.message import Message
import hashlib
from ipaddress import IPv4Network
import json
import shutil
import ssl
import subprocess
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest

import sys
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "https_chat"))
from gateway import Gateway, Handler, device_app_assets, private_binding, select_stock_scope, verify_private_certificate


class PrivateIngress(unittest.TestCase):
    def test_exact_rfc1918_and_narrow_peers(self):
        self.assertEqual(private_binding(None, None), ("127.0.0.1", None))
        address, peers = private_binding("10.42.7.12", "10.42.7.0/24")
        self.assertEqual(address, "10.42.7.12")
        self.assertEqual(peers, IPv4Network("10.42.7.0/24"))
        for bad in (
            ("0.0.0.0", "0.0.0.0/24"), ("127.0.0.1", "127.0.0.0/24"),
            ("8.8.8.8", "8.8.8.0/24"), ("172.15.0.1", "172.15.0.0/24"),
            ("10.42.7.12", "10.42.0.0/16"), ("10.42.7.0", "10.42.7.0/24"),
            ("10.42.7.255", "10.42.7.0/24"), ("10.42.8.12", "10.42.7.0/24"),
            ("10.42.07.12", "10.42.7.0/24"), (None, "10.42.7.0/24"),
            ("10.42.7.12", None), ("hostname", "10.42.7.0/24"),
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                private_binding(*bad)
        fake_gateway = SimpleNamespace(peer_network=peers, slots=threading.BoundedSemaphore(1))
        self.assertFalse(Gateway.verify_request(fake_gateway, None, ("10.42.8.9", 8443)))
        self.assertTrue(Gateway.verify_request(fake_gateway, None, ("10.42.7.9", 8443)))

    @unittest.skipUnless(shutil.which("openssl"), "Needs openssl")
    def test_certificate_matches_exact_ip_without_binding(self):
        with tempfile.TemporaryDirectory() as td:
            cert, key = Path(td) / "tls.crt", Path(td) / "tls.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=10.42.7.99", "-addext", "subjectAltName=IP:10.42.7.12",
                 "-out", str(cert), "-keyout", str(key)], check=True, capture_output=True,
            )
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            verify_private_certificate(context, cert, "10.42.7.12")
            verify_private_certificate(context, cert, "10.42.7.12", ca=cert)
            with self.assertRaises(ssl.SSLCertVerificationError):
                verify_private_certificate(context, cert, "10.42.7.99")

    def test_exact_origin_public_surface_and_live_registry(self):
        public_index = b'<link rel="manifest" href="/aura.webmanifest" /><div id="root"></div>'
        assets = device_app_assets(public_index)
        self.assertNotIn(b"aura-device-origin", assets["/cihaz"][0])
        assets["/aura.webmanifest"] = (b"{}", "application/manifest+json")
        assets = select_stock_scope(assets, "https://10.42.7.12:8443")
        self.assertNotIn("/aura.webmanifest", assets)
        self.assertIn(b'name="aura-device-origin" content="https://10.42.7.12:8443"', assets["/cihaz"][0])

        with tempfile.TemporaryDirectory() as td:
            registry = Path(td) / "devices"
            token = "aura-web-" + "x" * 43
            digest = hashlib.sha256(token.encode()).hexdigest()
            handler = Handler.__new__(Handler)
            handler.server = SimpleNamespace(host="10.42.7.12:8443", peer_network=IPv4Network("10.42.7.0/24"),
                                             devices=registry, stock_assets=assets)
            handler.headers = Message()
            handler.headers["Host"] = "10.42.7.12:8443"
            self.assertTrue(handler.correct_host())
            handler.headers["X-Forwarded-For"] = "10.42.7.9"
            self.assertFalse(handler.correct_host())
            del handler.headers["X-Forwarded-For"]
            handler.headers.replace_header("Host", "other-host")
            self.assertFalse(handler.correct_host())
            handler.headers.replace_header("Host", "10.42.7.12:8443")

            status = []
            handler.send_data = lambda code, *args: status.append(code)
            handler.fail = lambda code: status.append(code)
            for path, expected in (("/cihaz", 200), ("/", 404), ("/chat.js", 404), ("/api/assistant/respond", 404)):
                handler.path = path
                handler.do_GET()
                self.assertEqual(status.pop(), expected)

            handler.headers["Content-Length"] = "2"
            handler.headers["Content-Type"] = "application/json"
            handler.headers["Origin"] = "https://10.42.7.99:8443"
            handler.headers["Authorization"] = "Bearer " + token
            handler.path = "/chat/reply"
            import io
            handler.rfile = io.BytesIO(b"{}")
            handler.connection = SimpleNamespace(settimeout=lambda _: None)
            handler.do_POST()
            self.assertEqual(status.pop(), 403)

            registry.write_text(json.dumps({"device_sha256": [digest]}))
            registry.chmod(0o600)
            self.assertFalse(handler.device_allowed(token))
            handler.server.peer_network = None
            self.assertTrue(handler.device_allowed(token))  # Existing local compatibility.
            handler.server.peer_network = IPv4Network("10.42.7.0/24")
            record = {"version": 1, "account": "test", "sessions": [
                {"device": "pc", "digest": digest, "expires": int(time.time()) + 600},
            ]}
            registry.write_text(json.dumps(record))
            self.assertTrue(handler.device_allowed(token))
            record["sessions"][0]["expires"] = int(time.time()) - 1
            registry.write_text(json.dumps(record))
            self.assertFalse(handler.device_allowed(token))
