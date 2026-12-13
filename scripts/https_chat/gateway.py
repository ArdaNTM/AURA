"""TLS-only, conversation-only gateway; no Owner, tools, or generic proxy."""
from __future__ import annotations

import argparse
from contextlib import closing
import http.client
import io
import mimetypes
import os
from hashlib import sha256
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import ssl
import stat
import sys
import threading

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from aura_device_chat import ConversationError, _SERVICE_KEY, _port, _unique_pairs, _KEY_HEADER, _ROUTE, ask

DEVICE_KEY = re.compile(r"aura-web-[A-Za-z0-9_-]{43}")
DIGEST = re.compile(r"[0-9a-f]{64}")
ASSETS = {"/": ("index.html", "text/html"), "/chat.js": ("chat.js", "text/javascript")}
MAX_BODY = 17000


def load_stock(bundle: Path, expected_digest: str, expected_commit: str):
    """Reuse the paired Web artifact verifier and serve an immutable snapshot."""
    sys.path.insert(0, str(ROOT.parents[1] / "core" / "deployment" / "oci"))
    from oci_a1_web_bundle import HEX40, MANIFEST, MAX_BUNDLE, read_bundle
    from zipfile import ZipFile, BadZipFile
    if not DIGEST.fullmatch(expected_digest) or not HEX40.fullmatch(expected_commit):
        raise ValueError("Sabit Web paketi kimliği gerekli.")
    with os.fdopen(os.open(bundle, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as source:
        metadata = os.fstat(source.fileno())
        limit = MAX_BUNDLE + 2 * 1024 * 1024
        if not stat.S_ISREG(metadata.st_mode) or not 1 <= metadata.st_size <= limit:
            raise ValueError("Sınırlı normal Web ZIP dosyası gerekli.")
        payload = source.read(limit + 1)
    if len(payload) > limit or not hmac.compare_digest(sha256(payload).hexdigest(), expected_digest):
        raise ValueError("Web paketi özeti uyuşmuyor.")
    try:
        files = read_bundle(io.BytesIO(payload))
        with ZipFile(io.BytesIO(payload)) as archive:
            if json.loads(archive.read(MANIFEST)).get("commit") != expected_commit:
                raise ValueError("Web paketi commit kimliği uyuşmuyor.")
    except (BadZipFile, UnicodeError, RecursionError, RuntimeError) as error:
        raise ValueError("Web arşivi doğrulanamadı.") from error
    if not any(re.fullmatch(r"assets/DeviceChat-[A-Za-z0-9_-]+\.js", name) for name in files):
        raise ValueError("Derlenmiş AURA cihaz görünümü bulunamadı.")
    result = {"/cihaz": (files["index.html"], "text/html"),
              "/aura.webmanifest": (files["aura.webmanifest"], "application/manifest+json")}
    for name, body in files.items():
        if not name.startswith(("assets/", "app-icons/")):
            continue
        mime = "text/javascript" if name.endswith((".js", ".mjs")) else mimetypes.guess_type(name)[0]
        if mime:
            result["/" + name] = (body, mime)
    return result


def private_bytes(path: Path) -> bytes:
    # Only the gateway service user may read or replace its configuration.
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError("Özel yapılandırma dosyası gerekli.")
        data = stream.read(8193)
    if len(data) > 8192:
        raise ValueError("Yapılandırma çok büyük.")
    return data


def allowed(path: Path, key: str) -> bool:
    if DEVICE_KEY.fullmatch(key) is None:
        return False
    try:
        values = json.loads(private_bytes(path), object_pairs_hook=_unique_pairs)
        if (not isinstance(values, dict) or set(values) != {"device_sha256"}
                or not isinstance(values["device_sha256"], list) or len(values["device_sha256"]) > 32
                or any(not isinstance(item, str) or DIGEST.fullmatch(item) is None
                       for item in values["device_sha256"])):
            return False
        digest = sha256(key.encode("ascii")).hexdigest()
        return any(hmac.compare_digest(digest, item) for item in values["device_sha256"])
    except (OSError, ValueError, RecursionError):
        return False


class Gateway(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address, context):
        self.stock_assets = {}
        super().__init__(address, Handler)
        self.context = context
        self.slots = threading.BoundedSemaphore(16)
        self.inference = threading.BoundedSemaphore(1)

    def verify_request(self, request, client_address):
        return self.slots.acquire(blocking=False)

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(4)
            with self.context.wrap_socket(request, server_side=True) as conn:
                # The fixed upstream client has its own inference timeout.
                self.finish_request(conn, client_address)
        except (OSError, ValueError):
            pass
        finally:
            self.shutdown_request(request)
            self.slots.release()

    def handle_error(self, request, client_address):
        pass


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def start_response(self, code, kind, size=None):
        self.send_response(code)
        if size is not None:
            self.send_header("Content-Length", str(size))
        else:
            self.send_header("Connection", "close")
            self.close_connection = True
        for k, v in {
            "Content-Type": kind + "; charset=utf-8",
            "Cache-Control": "no-store",
            "Strict-Transport-Security": "max-age=31536000",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src 'self'; "
                                       "style-src 'self'; img-src 'self'; font-src 'self'; manifest-src 'self'; "
                                       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        }.items():
            self.send_header(k, v)
        self.end_headers()

    def send_data(self, code, payload, kind="application/json"):
        self.start_response(code, kind, len(payload))
        self.wfile.write(payload)

    def send_event(self, event):
        self.wfile.write((json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
        self.wfile.flush()

    def stream(self, key, message):
        opened = False
        held = ""
        secrets_ = (key, self.server.core_key)
        total_bytes = total_chars = 0

        def filtered(text, *, flush=False):
            nonlocal held
            held += text
            for secret in secrets_:
                held = held.replace(secret, "[gizli anahtar]")
            keep = 0
            if not flush:
                for secret in secrets_:
                    for n in range(1, min(len(secret) - 1, len(held)) + 1):
                        if held.endswith(secret[:n]):
                            keep = max(keep, n)
            out = held[:-keep] if keep else held
            held = held[-keep:] if keep else ""
            if out:
                self.send_event({"delta": out})

        try:
            body = json.dumps({"message": message}, ensure_ascii=False).encode()
            with closing(http.client.HTTPConnection("127.0.0.1", self.server.core_port, timeout=35)) as upstream:
                upstream.request("POST", _ROUTE, body, {
                    _KEY_HEADER: self.server.core_key,
                    "Content-Type": "application/json",
                    "Accept": "application/x-ndjson",
                    "Accept-Encoding": "identity",
                })
                with upstream.getresponse() as response:
                    if response.status != 200:
                        self.fail(response.status if response.status in {413, 422, 429} else 503)
                        return
                    if (response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                            != "application/x-ndjson"
                            or response.getheader("Content-Encoding", "identity") != "identity"):
                        self.fail(503)  # Old Core: no replay or transport downgrade.
                        return
                    if not allowed(self.server.devices, key):
                        self.fail(401)
                        return
                    self.start_response(200, "application/x-ndjson")
                    opened = True
                    while raw := response.readline(65537):
                        if not allowed(self.server.devices, key):
                            self.send_event({"error": "authorization_revoked"})
                            return
                        total_bytes += len(raw)
                        if len(raw) > 65536 or not raw.endswith(b"\n") or total_bytes > 262144:
                            raise ValueError("Invalid stream size")
                        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
                        if not isinstance(obj, dict):
                            raise ValueError("Invalid event")
                        if set(obj) == {"delta"} and isinstance(obj["delta"], str) and obj["delta"]:
                            delta = obj["delta"]
                            delta.encode("utf-8")
                            total_chars += len(delta)
                            if total_chars > 8000:
                                raise ValueError("Invalid text size")
                            filtered(delta)
                        elif obj == {"done": True} and obj["done"] is True:
                            filtered("", flush=True)
                            self.send_event({"done": True})
                            return
                        else:
                            raise ValueError("Core stream error")
                    raise ValueError("Missing completion")
        except (OSError, ValueError, RecursionError, http.client.HTTPException):
            # A disconnected browser can also make the error frame unwritable.
            try:
                if opened:
                    self.send_event({"error": "stream_interrupted"})
                else:
                    self.fail(503)
            except OSError:
                pass

    def reply(self, code, payload):
        self.send_data(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def fail(self, code):
        self.reply(code, {"error": "AURA sohbet isteği tamamlanamadı."})

    # Keep errors fixed even if the HTTP server rejects malformed syntax.
    def send_error(self, code, message=None, explain=None):
        self.fail(code)

    def correct_host(self):
        return (self.headers.get_all("Host") == [self.server.host]
                and self.headers.get("Sec-Fetch-Site") not in {"cross-site", "same-site"}
                and not any(k.lower() == "forwarded" or k.lower().startswith("x-forwarded-")
                            for k in self.headers))

    def do_GET(self):
        if not self.correct_host():
            self.fail(403)
        elif self.path in self.server.stock_assets:
            self.send_data(200, *self.server.stock_assets[self.path])
        elif self.path not in ASSETS:
            self.fail(404)
        else:
            name, mime = ASSETS[self.path]
            self.send_data(200, (ROOT / name).read_bytes(), mime)

    def do_POST(self):
        length = self.headers.get_all("Content-Length", [])
        if (len(length) != 1 or re.fullmatch(r"[0-9]{1,5}", length[0]) is None
                or not 1 <= int(length[0]) <= MAX_BODY):
            self.fail(413)
            return
        if "Transfer-Encoding" in self.headers:
            self.fail(415)
            return
        try:
            raw = self.rfile.read(int(length[0]))
            if len(raw) != int(length[0]):
                raise ValueError("Incomplete body")
        except (ValueError, TimeoutError):
            self.fail(422)
            return
        if not self.correct_host() or self.headers.get_all("Origin") != ["https://" + self.server.host]:
            self.fail(403)
            return
        if self.path != "/chat/reply":
            self.fail(404)
            return
        auth = self.headers.get_all("Authorization", [])
        key = auth[0][7:] if len(auth) == 1 and auth[0].startswith("Bearer ") else ""
        if not allowed(self.server.devices, key):
            self.fail(401)
            return
        if (self.headers.get_all("Content-Type") != ["application/json"]
                or "Content-Encoding" in self.headers or "Transfer-Encoding" in self.headers):
            self.fail(415)
            return
        if not self.server.inference.acquire(blocking=False):
            self.fail(429)
            return
        try:
            try:
                data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
                if (len(raw) != int(length[0]) or not isinstance(data, dict)
                        or set(data) != {"message"} or not isinstance(data["message"], str)
                        or not 1 <= len(data["message"].strip()) <= 4000):
                    raise ValueError("Invalid message")
                data["message"].encode("utf-8")
            except (ValueError, RecursionError, TimeoutError):
                self.fail(422)
                return
            if not allowed(self.server.devices, key):
                self.fail(401)
                return
            if key in data["message"] or self.server.core_key in data["message"]:
                self.fail(422)
                return
            if self.headers.get_all("Accept") == ["application/x-ndjson"]:
                self.stream(key, data["message"])
                return
            try:
                reply = ask(self.server.core_port, self.server.core_key, data["message"])
            except ConversationError:
                self.fail(503)
                return
            if not allowed(self.server.devices, key):
                self.fail(401)
                return
            self.reply(200, {"reply": reply.replace(key, "[gizli anahtar]")})
        finally:
            self.server.inference.release()


class Parser(argparse.ArgumentParser):
    def error(self, _message):
        self.exit(2, "Geçersiz seçenek. Yardım için --help kullan.\n")


def main():
    parser = Parser(description="İsteğe bağlı AURA HTTPS sohbet ağ geçidi")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    sub.add_parser("new-device", help="Yetkilendirilmemiş rastgele bir cihaz anahtarı üret")
    serve = sub.add_parser("serve")
    for flag in ("cert", "tls-key", "core-key-file", "devices"):
        serve.add_argument("--" + flag, required=True, type=Path)
    serve.add_argument("--port", type=_port, default=8443)
    serve.add_argument("--core-port", type=_port, default=8000)
    serve.add_argument("--stock-web-bundle", type=Path)
    serve.add_argument("--stock-web-sha256")
    serve.add_argument("--stock-web-commit")
    args = parser.parse_args()
    if args.command == "new-device":
        if not sys.stdout.isatty():
            parser.exit(2, "Cihaz anahtarı yalnızca terminalde gösterilir.\n")
        key = "aura-web-" + secrets.token_urlsafe(32)
        print("Cihaz anahtarı:", key)
        print("Cihaz izin listesine eklenecek SHA-256:", sha256(key.encode("ascii")).hexdigest())
        return 0
    try:
        key = private_bytes(args.core_key_file).decode("ascii").strip()
        if not _SERVICE_KEY.fullmatch(key):
            raise ValueError("Ayrı sohbet anahtarı gerekli.")
        private_bytes(args.devices)
        private_bytes(args.tls_key)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(args.cert, args.tls_key)
        identities = (args.stock_web_bundle, args.stock_web_sha256, args.stock_web_commit)
        if any(value is not None for value in identities) and not all(identities):
            raise ValueError("Web paketi, SHA-256 ve commit birlikte gerekli.")
        stock = load_stock(*identities) if all(identities) else {}
        with Gateway(("127.0.0.1", args.port), context) as gateway:
            gateway.stock_assets = stock
            gateway.host = "127.0.0.1" if args.port == 443 else f"127.0.0.1:{args.port}"
            gateway.core_port, gateway.core_key, gateway.devices = args.core_port, key, args.devices
            print(f"AURA HTTPS sohbeti: https://{gateway.host}/", flush=True)
            gateway.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (ImportError, ValueError, OSError):
        parser.exit(2, "HTTPS ağ geçidi başlatılamadı; özel dosyaları ve sertifikayı kontrol et.\n")


if __name__ == "__main__":
    sys.exit(main())
