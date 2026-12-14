"""Shared HTTP contract for same-machine AURA chat tools."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler
import http.client
import json
from pathlib import Path
import socket

ROOT = Path(__file__).resolve().parent
LIMIT = 4096
MAX_CHARS = 1000

def unique_pairs(items: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in items:
        if key in result:
            raise ValueError("Tekrarlı alan.")
        result[key] = value
    return result


class DemoHandler(BaseHTTPRequestHandler):
    def setup(self) -> None:
        self.request.settimeout(4)
        super().setup()

    def log_message(self, *_args: object) -> None:
        # Never retain chat contents, headers, or the request line.
        return

    @property
    def host(self) -> str:
        return f"127.0.0.1:{self.server.server_port}"

    def same_host(self) -> bool:
        return (self.headers.get_all("Host") == [self.host]
                and self.headers.get("Sec-Fetch-Site") not in {"cross-site", "same-site"})

    def respond(self, status: int, data: bytes = b"", kind: str = "application/json") -> None:
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; "
                         "style-src 'self'; connect-src 'self'; form-action 'none'; "
                         "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("Permissions-Policy", "microphone=(), camera=(), geolocation=()")
        self.end_headers()
        if data:
            self.wfile.write(data)

    def json(self, status: int, data: dict[str, str]) -> None:
        self.respond(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def fail(self, status: int) -> None:
        self.json(status, {"error": "Demo isteği kabul edilmedi."})

    def do_GET(self) -> None:
        if not self.same_host():
            self.fail(403)
            return
        asset = self.server.assets.get(self.path)
        if asset is None:
            self.fail(404)
            return
        self.respond(200, *asset)

    def do_POST(self) -> None:
        if not self.same_host() or self.headers.get_all("Origin") != [f"http://{self.host}"]:
            self.fail(403)
            return
        if self.path != "/demo/reply":
            self.fail(404)
            return
        if (self.headers.get_all("Content-Type") != ["application/json"]
                or self.headers.get("Transfer-Encoding") is not None
                or self.headers.get("Content-Encoding") is not None):
            self.fail(415)
            return
        sizes = self.headers.get_all("Content-Length", [])
        if len(sizes) != 1 or not sizes[0].isascii() or not sizes[0].isdecimal() or len(sizes[0]) > 4:
            self.fail(400)
            return
        size = int(sizes[0])
        if not 1 <= size <= LIMIT:
            self.fail(413)
            return
        try:
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError("Eksik sayfa isteği.")
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs)
            if not isinstance(body, dict) or set(body) != {"message"} or not isinstance(body["message"], str):
                raise ValueError("Geçersiz mesaj.")
            message = body["message"].strip()
            if not 1 <= len(message) <= MAX_CHARS:
                raise ValueError("Mesaj uzunluğu sınır dışında.")
        except (ValueError, RecursionError, socket.timeout):
            self.fail(400)
            return
        try:
            answer = self.server.reply(message)
        except (OSError, ValueError, KeyError, TypeError, RecursionError, http.client.HTTPException):
            self.fail(503)
            return
        self.json(200, {"reply": answer})
