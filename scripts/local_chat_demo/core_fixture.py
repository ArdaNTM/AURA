"""Fresh minimal AURA conversation route connected only to a fake local model."""
from __future__ import annotations

from contextlib import contextmanager, closing
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import secrets
import socket
import threading
import time

from fastapi import FastAPI
import uvicorn

from aura_core.application.device_conversation import PATH, install_device_conversation
from aura_core.application.device_sessions import ConversationDeviceSessions
from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig

REPLIES = {
    "selam": "Merhaba! Ben AURA’nın yerel sohbet demosuyum. Nasıl yardımcı olabilirim?",
    "yardım": "Burada bir Türkçe mesaj yazıp gönderme, yanıtı görme ve sohbeti temizleme akışını deneyebilirsin.",
    "gizlilik": "Bu demoda mesaj dosyaya kaydedilmez ve dışarı gönderilmez. Her yanıt sabit bir test yanıtıdır.",
}
DEFAULT_REPLY = "Mesajın ulaştı. Bu bir test yanıtı. İstersen «selam», «yardım» veya «gizlilik» yaz."
MODEL = "aura-demo-fixture:1"


class ModelFixture(BaseHTTPRequestHandler):
    def log_message(self, *_args: object) -> None:
        pass

    def setup(self) -> None:
        self.request.settimeout(4)
        super().setup()

    def do_POST(self) -> None:
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 1 <= n <= 12000:
                raise ValueError()
            data = json.loads(self.rfile.read(n))
            if data.get("model") != MODEL:
                raise ValueError()
            if self.path == "/api/show":
                result = {"capabilities": ["completion"], "model_info": {"general.architecture": "fixture"}}
            elif self.path == "/api/chat":
                if self.server.observe is not None:
                    self.server.observe(data["messages"])
                message = data["messages"][-1]["content"].lower().replace("i\u0307", "i")
                answer = REPLIES.get(message, DEFAULT_REPLY)
                if data.get("stream") is True:
                    self.stream(answer)
                    return
                result = {"done": True, "message": {"content": answer}}
            else:
                raise ValueError()
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError, RecursionError):
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        wire = json.dumps(result, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(wire)))
        self.end_headers()
        self.wfile.write(wire)


    def stream(self, answer: str):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        steps = [(answer[:12], False), (answer[12:], False), ("", True)]
        for idx, (part, done) in enumerate(steps):
            if idx == 1 and self.server.stream_gate is not None:
                self.server.stream_gate.wait(timeout=2)
            payload = json.dumps({"done": done, "message": {"content": part}}, ensure_ascii=False)
            try:
                self.wfile.write((payload + "\n").encode())
                self.wfile.flush()
            except OSError:
                return


@contextmanager
def isolated_reply(*, service_token: str | None = None, stream_gate: threading.Event | None = None,
                   observe=None):
    with HTTPServer(("127.0.0.1", 0), ModelFixture) as model, socket.socket() as sock:
        model.stream_gate = stream_gate
        model.observe = observe
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
        sessions = ConversationDeviceSessions(enabled=True, ttl_seconds=3600, capacity=1)
        issued = sessions.issue("demo-host", "demo-browser-bridge")
        # Satisfies the existing Core route's distinct owner-domain invariant.
        # This app contains no owner routes and the browser receives neither key.
        app.state.http_bearer_token = secrets.token_urlsafe(32)
        flag = "AURA_DEVICE_CONVERSATION_ENABLED"
        env_changes = {flag: "1"}
        if service_token is not None:
            env_changes["AURA_DEVICE_CONVERSATION_TOKEN"] = service_token
        previous = {name: os.environ.get(name) for name in env_changes}
        os.environ.update(env_changes)
        try:
            install_device_conversation(
                app,
                RuntimeConfig(runtime="ollama", model=MODEL, max_tokens=64),
                BackendConfig(endpoint=f"http://127.0.0.1:{model.server_port}", timeout=3),
                trusted_sessions=sessions if service_token is None else None,
            )
        finally:
            for name, old in previous.items():
                if old is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = old
        if [route.path for route in app.routes] != [PATH]:
            raise RuntimeError("Demo yalnızca AURA metin kanalını açabilir.")
        upstream = uvicorn.Server(uvicorn.Config(
            app, log_level="critical", access_log=False, proxy_headers=False,
            server_header=False, timeout_graceful_shutdown=3,
        ))
        model_thread = threading.Thread(target=model.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        worker = threading.Thread(target=upstream.run, kwargs={"sockets": [sock]}, daemon=True)
        model_thread.start()
        worker.start()

        def reply(message: str) -> str:
            body = json.dumps({"message": message}, ensure_ascii=False).encode("utf-8")
            # No redirects or proxies; the route, headers and port are internal.
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
                connection.request("POST", PATH, body, {
                    "Content-Type": "application/json",
                    "X-Aura-Device-Session": issued.bearer,
                    "Accept-Encoding": "identity",
                })
                with connection.getresponse() as response:
                    if response.status != 200 or response.getheader("Content-Encoding", "identity") != "identity":
                        raise ValueError("Yerel test kanalı hazır değil.")
                    raw = response.read(2049)
            if len(raw) > 2048:
                raise ValueError("Yerel test yanıtı beklenen biçimde değil.")
            answer = json.loads(raw)["assistant_reply"]
            if answer not in {*REPLIES.values(), DEFAULT_REPLY}:
                raise ValueError("Yanıt sabit test metni değil.")
            return answer

        try:
            deadline = time.monotonic() + 5
            while not upstream.started and worker.is_alive() and time.monotonic() < deadline:
                time.sleep(.025)
            if not upstream.started:
                raise RuntimeError("Yerel test kanalı başlatılamadı.")
            yield reply if service_token is None else port
        finally:
            upstream.should_exit = True
            worker.join(timeout=5)
            model.shutdown()
            model_thread.join(timeout=3)
