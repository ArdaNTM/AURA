"""TLS entrypoint test using the real isolated Core route and synthetic inference."""
from hashlib import sha256
from contextlib import closing, contextmanager
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]

CORE_KEY = "aura-chat-" + "c" * 43
ONE = "aura-web-" + "a" * 43
TWO = "aura-web-" + "b" * 43


@contextmanager
def conversation(gate, observe=None):
    if os.environ.get("AURA_GATEWAY_REAL_CORE_FIXTURE") == "1":
        sys.path.insert(0, str(ROOT / "scripts" / "local_chat_demo"))
        try:
            from core_fixture import isolated_reply
        finally:
            sys.path.pop(0)
        with isolated_reply(service_token=CORE_KEY, stream_gate=gate, observe=observe) as port:
            yield port
        return

    class Contract(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if (self.path != "/api/device/conversation"
                    or self.headers.get("X-AURA-Conversation-Token") != CORE_KEY
                    or "Authorization" in self.headers or "Origin" in self.headers
                    or set(body) not in ({"message"}, {"message", "saved_clip"}, {"message", "saved_clips"})):
                self.send_error(403)
                return
            if observe is not None:
                # Match the capture shape of the real Core/Ollama branch.
                payload = [{"role": "system", "content": "fixture"}]
                if "saved_clip" in body:
                    payload.append({"role": "user", "content": json.dumps({"alıntı": body["saved_clip"]})})
                if "saved_clips" in body:
                    payload.append({"role": "user", "content": json.dumps({"alıntılar": body["saved_clips"]})})
                observe([*payload, {"role": "user", "content": body["message"]}])
            if self.headers.get("Accept") == "application/x-ndjson":
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                for idx, item in enumerate(({"delta": "Merhaba"}, {"delta": ", test yanıtı."}, {"done": True})):
                    if idx == 1:
                        gate.wait(timeout=2)
                    try:
                        self.wfile.write((json.dumps(item, ensure_ascii=False) + "\n").encode())
                        self.wfile.flush()
                    except OSError:
                        return
                return
            body = json.dumps({"assistant_reply": "Merhaba, test yanıtı."}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Contract) as core:
        thread = threading.Thread(target=core.serve_forever, daemon=True)
        thread.start()
        try:
            yield core.server_port
        finally:
            core.shutdown()
            thread.join(3)


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux/openssl")
class GatewayEntry(unittest.TestCase):
    def test_https_fixed_core_conversation_and_revocation(self):
        gate = threading.Event()
        with tempfile.TemporaryDirectory() as tmp, conversation(gate) as core_port:
            d = Path(tmp)
            cert, key = d / "tls.crt", d / "tls.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                 "-out", str(cert), "-keyout", str(key)], check=True, capture_output=True,
            )
            core_key = d / "core-key"
            core_key.write_text(CORE_KEY)
            core_key.chmod(0o600)
            devices = d / "devices"
            def authorize(*keys):
                successor = d / "next"
                successor.write_text(json.dumps({"device_sha256": [sha256(k.encode()).hexdigest() for k in keys]}))
                successor.chmod(0o600)
                successor.replace(devices)
            authorize(ONE, TWO)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            context = ssl.create_default_context(cafile=str(cert))
            origin = f"https://127.0.0.1:{port}"
            command = [sys.executable, "-B", str(ROOT / "scripts/https_chat/gateway.py"), "serve",
                       "--cert", str(cert), "--tls-key", str(key), "--devices", str(devices),
                       "--core-key-file", str(core_key), "--port", str(port), "--core-port", str(core_port)]
            stock = os.environ.get("AURA_GATEWAY_STOCK_WEB_BUNDLE")
            stock_commit, stock_sha = None, None
            if stock:
                stock_commit = os.environ["AURA_GATEWAY_STOCK_WEB_COMMIT"]
                stock_sha = sha256(Path(stock).read_bytes()).hexdigest()
                command.extend(("--stock-web-bundle", stock, "--stock-web-sha256", stock_sha,
                                "--stock-web-commit", stock_commit))
            with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                def request(method="POST", path="/chat/reply", token=ONE, host_origin=origin):
                    with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=5)) as conn:
                        headers = {}
                        body = None
                        if method == "POST":
                            headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                                       "Origin": host_origin}
                            body = json.dumps({"message": "selam"})
                        conn.request(method, path, body=body, headers=headers)
                        r = conn.getresponse()
                        return r.status, r.read()
                try:
                    deadline = time.monotonic() + 8
                    while time.monotonic() < deadline:
                        try:
                            code, html = request("GET", "/")
                            break
                        except ConnectionRefusedError:
                            time.sleep(.05)
                    else:
                        self.fail("gateway did not start")
                    self.assertEqual(code, 200)
                    self.assertIn(b"AURA", html)
                    code, device_html = request("GET", "/cihaz")
                    self.assertEqual(code, 200 if stock else 404)
                    if stock:
                        self.assertIn(b'<div id="root"></div>', device_html)
                        self.assertIn(b'href="/cihaz.webmanifest"', device_html)
                        self.assertNotIn(b"/cihaz.webmanifest", html)
                        status, body = request("GET", "/cihaz.webmanifest")
                        self.assertEqual(status, 200)
                        manifest = json.loads(body)
                        self.assertEqual(
                            [manifest[key] for key in ("id", "start_url", "scope")],
                            ["/cihaz"] * 3,
                        )
                        self.assertEqual(manifest["display"], "standalone")
                        for icon in manifest["icons"]:
                            self.assertEqual(request("GET", icon["src"])[0], 200)
                        self.assertNotIn("serviceworker", manifest)
                        self.assertNotIn("shortcuts", manifest)
                        self.assertEqual(request("GET", "/cihaz/sw.js")[0], 404)
                        self.assertEqual(request("GET", "/cihaz/owner")[0], 404)
                        self.assertEqual(json.loads(request("GET", "/aura.webmanifest")[1])["start_url"], "./")
                    else:
                        self.assertEqual(request("GET", "/cihaz.webmanifest")[0], 404)
                    if stock:
                        self.assertEqual(request("GET", "/index.html")[0], 404)
                        self.assertEqual(request("GET", "/AURA-WEB-BUNDLE.json")[0], 404)
                        self.assertEqual(request("GET", "/api/assistant/respond")[0], 404)
                    for text in (CORE_KEY, ONE, TWO):
                        self.assertNotIn(text.encode(), html)
                    self.assertEqual(request(token="")[0], 401)
                    self.assertEqual(request(token=CORE_KEY)[0], 401)
                    self.assertEqual(request(host_origin="https://invalid.example")[0], 403)
                    self.assertEqual(request(path="/api/assistant/respond")[0], 404)
                    status, payload = request()
                    self.assertEqual(status, 200)
                    self.assertIn("Merhaba", json.loads(payload)["reply"])
                    self.assertEqual(request(token=TWO)[0], 200)

                    def begin_stream(conn, token):
                        conn.request("POST", "/chat/reply", body='{"message":"selam"}', headers={
                            "Authorization": f"Bearer {token}", "Content-Type": "application/json",
                            "Origin": origin, "Accept": "application/x-ndjson",
                        })
                        stream = conn.getresponse()
                        self.assertEqual(stream.status, 200)
                        self.assertIn("application/x-ndjson", stream.getheader("Content-Type"))
                        self.assertIn("Merhab", json.loads(stream.readline())["delta"])
                        return stream

                    with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=5)) as conn:
                        # First text actually arrives while the provider still holds the remainder.
                        with begin_stream(conn, ONE) as reply:
                            self.assertFalse(gate.is_set())
                            authorize(TWO)
                            gate.set()
                            self.assertEqual(json.loads(reply.readline()), {"error": "authorization_revoked"})
                    self.assertEqual(request(token=ONE)[0], 401)
                    with closing(http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=5)) as conn:
                        with begin_stream(conn, TWO) as reply:
                            tail = [json.loads(line) for line in reply]
                            self.assertTrue(tail[-1]["done"])
                            self.assertNotIn(CORE_KEY, str(tail))
                    if chrome := os.environ.get("AURA_GATEWAY_CHROMIUM"):
                        from playwright.sync_api import sync_playwright
                        with sync_playwright() as pw:
                            browser = pw.chromium.launch(executable_path=chrome, args=["--no-sandbox"])
                            for width in (1280, 390):
                                # Local ephemeral certificate; the separate HTTPS
                                # requests above verify its explicit trust pin.
                                page = browser.new_page(ignore_https_errors=True,
                                                        viewport={"width": width, "height": 900})
                                visited = []
                                page.on("request", lambda request: visited.append(request.url))
                                page.goto(origin + ("/cihaz" if stock else ""))
                                if stock:
                                    page.get_by_role("heading", name="AURA cihaz sohbeti").wait_for()
                                    cdp = page.context.new_cdp_session(page)
                                    app = cdp.send("Page.getAppManifest")
                                    self.assertEqual(app["url"], origin + "/cihaz.webmanifest")
                                    self.assertEqual(app["errors"], [])
                                    self.assertEqual(
                                        cdp.send("Page.getInstallabilityErrors")["installabilityErrors"],
                                        [],
                                    )
                                    url = json.loads(app["data"])["start_url"]
                                    page.goto(origin + url)
                                    page.get_by_role("heading", name="AURA cihaz sohbeti").wait_for()
                                    self.assertEqual(page.url, origin + "/cihaz")
                                    self.assertFalse(page.evaluate("Boolean(navigator.serviceWorker.controller)"))
                                    self.assertEqual(page.evaluate("navigator.serviceWorker.getRegistrations().then(r => r.length)"), 0)
                                page.get_by_label("Bu cihazın sohbet anahtarı").fill(TWO)
                                page.get_by_label("Mesajın").fill("Merhaba AURA")
                                gate.clear()
                                page.get_by_role("button", name="Gönder").click()
                                page.get_by_role("log").get_by_text("AURA: ", exact=False).wait_for(timeout=7000)
                                page.get_by_role("button", name="Yanıtı durdur").click(timeout=1500)
                                self.assertIn("durduruldu", page.get_by_role("status").inner_text())
                                gate.set()
                                page.get_by_role("button", name="Anahtarı ve sohbeti temizle").click()
                                self.assertEqual(page.get_by_label("Bu cihazın sohbet anahtarı").input_value(), "")
                                self.assertEqual(page.get_by_role("log").inner_text(), "")
                                if stock:
                                    self.assertTrue(any("DeviceChat-" in url for url in visited))
                                    self.assertFalse(any("/assets/App-" in url or "/api/" in url for url in visited))
                                    self.assertTrue(all(url.startswith(origin + "/") for url in visited))
                                page.close()
                            browser.close()
                    authorize(TWO)
                    self.assertEqual(request()[0], 401)
                    self.assertEqual(request(token=TWO)[0], 200)
                    devices.chmod(0o644)
                    self.assertEqual(request(token=TWO)[0], 401)
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=10)
