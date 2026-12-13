"""Owner-initiated local registry and live HTTPS session expiry."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest

from test_gateway import conversation

ROOT = Path(__file__).resolve().parents[2]
GATEWAY = ROOT / "scripts/https_chat/gateway.py"
CORE_KEY = "aura-chat-" + "c" * 43
SESSION = re.compile(rb"aura-web-[A-Za-z0-9_-]{43}")


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux/openssl")
class Sessions(unittest.TestCase):
    def command(self, *args, tty=False):
        command = [sys.executable, "-B", str(GATEWAY), *map(str, args)]
        if not tty:
            return subprocess.run(command, capture_output=True, timeout=5)
        import errno
        import pty
        r, w = pty.openpty()
        try:
            child = subprocess.Popen(command, stdout=w, stderr=w)
        finally:
            os.close(w)
        try:
            child.wait(timeout=5)
            data = bytearray()
            while True:
                try:
                    piece = os.read(r, 1024)
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
                if not piece:
                    break
                data.extend(piece)
            self.assertEqual(child.returncode, 0, bytes(data))
            return SESSION.search(data).group().decode("ascii")
        finally:
            os.close(r)

    def test_seed_rotate_revoke_expire(self):
        import threading
        ready = threading.Event()
        ready.set()
        with tempfile.TemporaryDirectory() as td, conversation(ready) as core_port:
            d = Path(td)
            registry = d / "registry.json"
            init = ("init-sessions", "--registry", registry, "--account", "my-account")
            self.assertEqual(self.command(*init).returncode, 0)
            self.assertEqual(self.command(*init).returncode, 2)
            self.assertEqual(registry.stat().st_mode & 0o777, 0o600)
            def issue(device, **options):
                return self.command("issue-session", "--registry", registry, "--device", device, **options)
            self.assertEqual(issue("pc").returncode, 2, "token cannot be written to a pipe")
            pc = issue("pc", tty=True)
            tablet = issue("tablet", tty=True)
            saved = json.loads(registry.read_bytes())
            self.assertEqual(saved["account"], "my-account")
            self.assertNotIn(pc, registry.read_text())
            self.assertNotIn(tablet, registry.read_text())
            self.assertIn(hashlib.sha256(pc.encode()).hexdigest(), registry.read_text())
            self.assertTrue(all(time.time() + 3500 < item["expires"] < time.time() + 3700
                                for item in saved["sessions"]))
            cert, key = d / "tls.crt", d / "tls.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                 "-out", str(cert), "-keyout", str(key)], check=True, capture_output=True,
            )
            core_key = d / "core.key"
            core_key.write_text(CORE_KEY)
            core_key.chmod(0o600)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            context = ssl.create_default_context(cafile=str(cert))
            origin = f"https://127.0.0.1:{port}"
            command = [sys.executable, "-B", str(GATEWAY), "serve", "--cert", str(cert),
                       "--tls-key", str(key), "--devices", str(registry), "--core-key-file",
                       str(core_key), "--port", str(port), "--core-port", str(core_port)]
            with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                def chat(token):
                    client = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=5)
                    try:
                        client.request("POST", "/chat/reply", body='{"message":"selam"}',
                                       headers={"Authorization": f"Bearer {token}", "Origin": origin,
                                                "Content-Type": "application/json"})
                        with client.getresponse() as response:
                            return response.status
                    finally:
                        client.close()
                try:
                    deadline = time.monotonic() + 5
                    while True:
                        try:
                            self.assertEqual(chat(pc), 200)
                            break
                        except ConnectionRefusedError:
                            if time.monotonic() >= deadline:
                                raise
                            time.sleep(.05)
                    self.assertEqual(chat(tablet), 200)
                    newer = issue("pc", tty=True)
                    self.assertEqual(chat(pc), 401)
                    self.assertEqual(chat(newer), 200)
                    self.assertEqual(chat(tablet), 200)
                    self.assertEqual(self.command("revoke-session", "--registry", registry,
                                                  "--device", "pc").returncode, 0)
                    self.assertEqual(chat(newer), 401)
                    self.assertEqual(chat(tablet), 200)
                    # Atomically simulate clock reaching this session's expiry.
                    expired = json.loads(registry.read_bytes())
                    expired["sessions"][0]["expires"] = int(time.time()) - 1
                    replacement = d / "expired"
                    replacement.write_text(json.dumps(expired))
                    replacement.chmod(0o600)
                    replacement.replace(registry)
                    self.assertEqual(chat(tablet), 401)
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
