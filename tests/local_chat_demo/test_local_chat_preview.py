"""Existing Core text channel, hidden credential prompt, and browser preview."""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import re
import select
import signal
import subprocess
import sys
import time
import unittest
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts" / "local_chat_demo"
PREFIX = [sys.executable, "-B", str(SCRIPTS / "preview.py"), "--preview"]
TOKEN = "aura-chat-" + "x" * 43
OWNER_SENTINEL = "owner-secret-never-forwarded"
OPENER = build_opener(ProxyHandler({}))


def env():
    return {
        "PATH": os.defpath,
        "PYTHONIOENCODING": "utf-8",
        "HTTP_PROXY": "http://127.0.0.1:1",
        "NO_PROXY": "",
        "AURA_DEVICE_CONVERSATION_TOKEN": "aura-chat-" + "z" * 43,
        "AURA_API_BEARER_TOKEN": OWNER_SENTINEL,
    }


class PreviewEntryPoint(unittest.TestCase):
    def test_non_interactive_never_accepts_ambient_secret_or_echoes_input(self):
        for args in (PREFIX, PREFIX + ["--token", TOKEN]):
            with self.subTest(extra=len(args)):
                result = subprocess.run(args, input=TOKEN + "\n", env=env(),
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 2)
                self.assertNotIn(TOKEN, result.stderr + result.stdout)
                self.assertNotIn("http://127.0.0.1", result.stdout)

    @unittest.skipUnless(sys.platform.startswith("linux"), "PTY entrypoint test runs on Linux")
    def test_open_preview_and_submit_to_real_core_route(self):
        import pty
        from contextlib import contextmanager

        sys.path.insert(0, str(SCRIPTS))
        try:
            from core_fixture import isolated_reply
        finally:
            sys.path.pop(0)

        @contextmanager
        def terminal(core_port):
            master, tty = pty.openpty()
            output = bytearray()

            def expect(pattern):
                end = time.monotonic() + 8
                while (match := re.search(pattern, output)) is None and time.monotonic() < end:
                    if select.select([master], [], [], max(0, end - time.monotonic()))[0]:
                        try:
                            chunk = os.read(master, 4096)
                        except OSError as error:
                            if error.errno != errno.EIO:
                                raise
                            break
                        if not chunk:
                            break
                        output.extend(chunk)
                match = re.search(pattern, output)
                self.assertIsNotNone(match)
                return match

            try:
                with subprocess.Popen(PREFIX + ["--core-port", str(core_port)], stdin=tty, stdout=tty,
                                      stderr=tty, start_new_session=True, env=env()) as process:
                    try:
                        expect(rb"AURA sohbet .*: $")
                        os.write(master, (TOKEN + "\n").encode())
                        line = expect(rb"(http://127\.0\.0\.1:[0-9]+)/")
                        yield line[1].decode()
                        self.assertNotIn(TOKEN.encode(), output)
                        self.assertNotIn(OWNER_SENTINEL.encode(), output)
                    finally:
                        if process.poll() is None:
                            process.send_signal(signal.SIGINT)
                        try:
                            process.wait(5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(3)
            finally:
                os.close(master)
                os.close(tty)

        with isolated_reply(service_token=TOKEN) as core_port, terminal(core_port) as base:
            def post(path, headers=None, raw=None):
                return Request(base + path, data=raw or b'{"message":"selam"}',
                               headers={"Origin": base, "Content-Type": "application/json", **(headers or {})})

            for path in ("/", "/demo.js"):
                with OPENER.open(base + path, timeout=4) as response:
                    self.assertIsNone(response.headers["Set-Cookie"])
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    self.assertNotIn(TOKEN.encode(), response.read())
            for req, status in (
                (post("/demo/reply", {"Origin": "http://untrusted.invalid"}), 403),
                (post("/demo/reply", {"Host": "invalid.local"}), 403),
                (post("/demo/reply", {"Forwarded": "for=192.0.2.1"}), 403),
                (post("/demo/reply", {"X-Forwarded-For": "192.0.2.1"}), 403),
                (post("/api/assistant/respond"), 404),
                (post("/api/device/conversation"), 404),
                (post("/demo/reply", raw=b'{"message":"selam","endpoint":"other"}'), 400),
            ):
                with self.subTest(path=req.selector, status=status):
                    with self.assertRaises(HTTPError) as error:
                        OPENER.open(req, timeout=4)
                    self.assertEqual(error.exception.code, status)
                    self.assertNotIn(TOKEN.encode(), error.exception.read())
                    error.exception.close()
            with OPENER.open(post("/demo/reply"), timeout=6) as response:
                self.assertIn("yerel sohbet demosuyum", json.load(response)["reply"])

            chrome = os.getenv("AURA_PREVIEW_TEST_CHROMIUM")
            if chrome:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as driver:
                    browser = driver.chromium.launch(executable_path=chrome, headless=True,
                                                     args=["--no-sandbox", "--no-proxy-server"])
                    for width in (1280, 390):
                        page = browser.new_page(viewport={"width": width, "height": 800})
                        requests = []
                        page.on("request", lambda request: requests.append(request))
                        page.goto(base)
                        page.get_by_label("Mesajın").fill("gizlilik")
                        page.get_by_role("button", name="Gönder").click()
                        reply = page.get_by_text("AURA: Bu demoda", exact=False)
                        reply.wait_for()
                        self.assertIn("sabit", reply.inner_text())
                        self.assertTrue(all(request.url.startswith(base + "/") for request in requests))
                        outs = [request for request in requests if request.method == "POST"]
                        self.assertEqual([request.url for request in outs], [base + "/demo/reply"])
                        self.assertNotIn(TOKEN, str(outs[0].all_headers()))
                        self.assertEqual(outs[0].post_data_json, {"message": "gizlilik"})
                        page.get_by_role("button", name="Sohbeti temizle").click()
                        self.assertEqual(page.get_by_role("log").inner_text(), "")
                        page.close()
                    browser.close()
