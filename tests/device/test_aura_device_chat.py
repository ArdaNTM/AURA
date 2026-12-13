from __future__ import annotations

from contextlib import contextmanager
import errno
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import unittest
import warnings
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "aura_device_chat.py"
SPEC = importlib.util.spec_from_file_location("aura_device_chat", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
client = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(client)
KEY = "aura-chat-" + "x" * 43
OWNER_KEY = "owner-credential-never-forwarded"


@contextmanager
def local_server(*, status=200, body=b'{"assistant_reply":"Yerel deneme."}', headers=None, before_reply=None):
    calls = []
    supplied_headers = headers if headers is not None else {"Content-Type": "application/json"}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            calls.append((
                self.path,
                dict(self.headers.items()),
                json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
            ))
            if before_reply is not None:
                before_reply(len(calls))
            try:
                self.send_response(status)
                for name, value in supplied_headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                if before_reply is None:
                    raise

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        try:
            yield server.server_port, calls
        finally:
            server.shutdown()
            thread.join(timeout=3)


class DeviceChatTests(unittest.TestCase):
    def test_strict_loopback_contract(self):
        with local_server() as (port, calls):
            message = "Türkçe yanıta hazır mısın?"
            self.assertEqual(client.ask(port, KEY, message), "Yerel deneme.")
        self.assertEqual(len(calls), 1)
        route, headers, payload = calls[0]
        self.assertEqual(route, "/api/device/conversation")
        self.assertEqual(headers["Host"], f"127.0.0.1:{port}")
        self.assertEqual(headers["X-AURA-Conversation-Token"], KEY)
        self.assertNotIn("Authorization", headers)
        self.assertNotIn("Cookie", headers)
        self.assertEqual(payload, {"message": message})

    def test_invalid_key_or_message_sends_no_request(self):
        with local_server() as (port, calls):
            for token, message in [(OWNER_KEY, "Merhaba"), (KEY, ""), (KEY, "a" * 4001)]:
                with self.subTest(message_length=len(message)):
                    with self.assertRaises(client.ConversationError):
                        client.ask(port, token, message)
            self.assertEqual(calls, [])

    def test_http_redirect_not_followed_and_error_body_not_echoed(self):
        with local_server(status=307, headers={"Location": "http://127.0.0.1:1/"}) as (port, calls):
            with self.assertRaisesRegex(client.ConversationError, "beklenmeyen"):
                client.ask(port, KEY, "AURA?")
            self.assertEqual(len(calls), 1)

        with local_server(status=401, body=KEY.encode()) as (port, _):
            with self.assertRaisesRegex(client.ConversationError, r"^Sohbet anahtarı kabul edilmedi\.$"):
                client.ask(port, KEY, "AURA?")

    def test_invalid_replies_are_rejected(self):
        for body, headers in [
            (b'{"assistant_reply":"a","assistant_reply":"b"}', {"Content-Type": "application/json"}),
            (b'{"assistant_reply":["not text"]}', {"Content-Type": "application/json"}),
            (b'{"assistant_reply":"yes","other":true}', {"Content-Type": "application/json"}),
            (b' ' * (64 * 1024 + 1), {"Content-Type": "application/json"}),
            (b'{"assistant_reply":"yes"}', {"Content-Type": "application/json", "Content-Encoding": "gzip"}),
            (b'{"assistant_reply":"yes"}', {"Content-Type": "text/plain"}),
        ]:
            with self.subTest(body=body[:40], headers=headers):
                with local_server(body=body, headers=headers) as (port, _):
                    with self.assertRaises(client.ConversationError):
                        client.ask(port, KEY, "AURA?")

    def test_model_reply_cannot_emit_terminal_control_codes(self):
        data = {"assistant_reply": "Merhaba.\n\x1b[2J\x00Dünya."}
        with local_server(body=json.dumps(data).encode()) as (port, _):
            self.assertEqual(client.ask(port, KEY, "Merhaba"), "Merhaba.\n[2JDünya.")

    def test_cli_aborts_when_getpass_would_echo(self):
        def unsafe_fallback(_prompt):
            warnings.warn("getpass fallback", client.getpass.GetPassWarning)
            self.fail("echo fallback must never run")

        with (patch.object(client.sys.stdin, "isatty", return_value=True),
              patch.object(client.sys.stderr, "isatty", return_value=True),
              patch.object(client.getpass, "getpass", side_effect=unsafe_fallback)):
            with self.assertRaisesRegex(client.ConversationError, "gizli giriş kullanılamıyor"):
                client._credential()

    def test_an_echoed_key_is_not_displayed(self):
        with local_server(body=json.dumps({"assistant_reply": KEY}).encode()) as (port, _):
            self.assertEqual(client.ask(port, KEY, "AURA?"), "[gizli anahtar]")

    def test_cli_refuses_noninteractive_input_without_echo(self):
        with local_server() as (port, calls):
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), "--port", str(port)],
                input=KEY + "\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                timeout=5,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("etkileşimli bir terminal gerekli", proc.stderr)
            self.assertNotIn(KEY, proc.stderr + proc.stdout)
            self.assertEqual(calls, [])

    def test_cli_never_echoes_a_secret_mistakenly_passed_as_argument(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--token", KEY],
            capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            timeout=5,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn(KEY, proc.stderr + proc.stdout)
        self.assertIn("Geçersiz seçenek", proc.stderr)

    @unittest.skipUnless(sys.platform.startswith("linux"), "PTY entrypoint test runs on Linux")
    def test_cli_two_turns_with_hidden_token_and_no_shared_context(self):
        self._exercise_terminal(cancel_first=False)

    @unittest.skipUnless(sys.platform.startswith("linux"), "PTY entrypoint test runs on Linux")
    def test_cli_cancels_wait_without_replay_or_exit(self):
        self._exercise_terminal(cancel_first=True)

    def _exercise_terminal(self, *, cancel_first):
        import pty
        import select

        first_received, release_first = threading.Event(), threading.Event()

        def delay_first(number):
            if number == 1:
                first_received.set()
                release_first.wait(8)

        with local_server(before_reply=delay_first if cancel_first else None) as (port, calls):
            master, terminal = pty.openpty()
            output = bytearray()

            def expect(fragment: str) -> None:
                target = fragment.encode("utf-8")
                end = time.monotonic() + 5
                while target not in output and time.monotonic() < end:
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
                self.assertIn(target, output)

            try:
                with subprocess.Popen(
                    [sys.executable, str(SCRIPT), "--port", str(port)],
                    stdin=terminal, stdout=terminal, stderr=terminal,
                    start_new_session=True,
                    env={
                        **os.environ,
                        "PYTHONIOENCODING": "utf-8",
                        "HTTP_PROXY": "http://127.0.0.1:1",
                        "NO_PROXY": "",
                        "AURA_API_BEARER_TOKEN": OWNER_KEY,
                    },
                ) as proc:
                    try:
                        expect("AURA sohbet anahtarı (gizli): ")
                        os.write(master, (KEY + "\n").encode())
                        expect("Sen: ")
                        os.write(master, "Birinci soru.\n".encode())
                        if cancel_first:
                            self.assertTrue(first_received.wait(5))
                            proc.send_signal(signal.SIGINT)
                            expect("Yanıtı bekleme iptal edildi.")
                            self.assertNotIn(b"AURA: Yerel deneme.", output)
                        else:
                            expect("AURA: Yerel deneme.")
                        before = bytes(output)
                        output.clear()
                        os.write(master, "İkinci soru.\n".encode("utf-8"))
                        expect("AURA: Yerel deneme.")
                        self.assertNotIn(KEY.encode(), before + output)
                        self.assertNotIn(OWNER_KEY.encode(), before + output)
                        os.write(master, "/çık\n".encode())
                        self.assertEqual(proc.wait(timeout=5), 0)
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait(timeout=5)
            finally:
                release_first.set()
                os.close(master)
                os.close(terminal)
            self.assertEqual([body for _, _, body in calls], [
                {"message": "Birinci soru."}, {"message": "İkinci soru."},
            ])
            self.assertTrue(all(headers["X-AURA-Conversation-Token"] == KEY for _, headers, _ in calls))
            self.assertTrue(all("Authorization" not in headers for _, headers, _ in calls))
