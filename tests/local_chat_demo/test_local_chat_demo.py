"""Actual opt-in demo CLI and browser-facing HTTP contract."""
from __future__ import annotations

import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import unittest
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "local_chat_demo" / "serve.py"
OPENER = build_opener(ProxyHandler({}))


class TestLocalChatDemo(unittest.TestCase):
    def setUp(self):
        env = {"PATH": os.defpath, "PYTHONPATH": str(ROOT / "core" / "src"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        self.process = subprocess.Popen([sys.executable, "-B", str(SCRIPT), "--demo", "--port", "0"],
                                        cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True)
        self.addCleanup(self.cleanup_process)
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            self.assertTrue(selector.select(10), "demo did not start")
        line = self.process.stdout.readline().strip()
        self.assertRegex(line, r"^AURA sohbet demosu: http://127\.0\.0\.1:[0-9]+/$")
        self.base = line.split(": ", 1)[1].rstrip("/")

    def cleanup_process(self):
        self.process.send_signal(2)
        try:
            self.process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.communicate(timeout=5)

    def test_turkish_home_and_fixed_response(self):
        with OPENER.open(self.base + "/", timeout=4) as response:
            self.assertIn(b'lang="tr"', response.read())
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertIsNone(response.headers["Set-Cookie"])
            self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
        private = "Örnek özel giriş"
        with OPENER.open(self.post("/demo/reply", json.dumps({"message": private}).encode()), timeout=6) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            body = json.load(response)
            self.assertEqual(set(body), {"reply"})
            self.assertIn("test yanıtı", body["reply"])
            self.assertNotIn(private, body["reply"])

    def test_only_exact_demo_path_with_valid_json_and_origin(self):
        for req, code in (
            (self.post("/demo/reply", b'{"message":"selam"}', origin="http://example.test"), 403),
            (self.post("/demo/reply", b'{"message":"selam"}', headers={"Host": "localhost"}), 403),
            (self.post("/demo/reply", b'{"message":"selam","message":"yardim"}'), 400),
            (self.post("/demo/reply", b'{"message":"selam","history":[]}'), 400),
            (self.post("/demo/reply", b'{"message":"' + b'a' * 4096 + b'"}'), 413),
            (self.post("/api/device/conversation", b'{"message":"selam"}'), 404),
            (self.post("/api/assistant/respond", b'{"message":"selam"}'), 404),
        ):
            with self.subTest(path=req.selector, code=code):
                with self.assertRaises(HTTPError) as raised:
                    OPENER.open(req, timeout=4)
                self.assertEqual(raised.exception.code, code)
                raised.exception.close()

    def post(self, path, body, origin=None, headers=None):
        return Request(self.base + path, data=body, headers={
            "Content-Type": "application/json", "Origin": origin or self.base, **(headers or {}),
        })


if __name__ == "__main__":
    unittest.main()
