"""Opt-in browser preview for a trusted, same-computer AURA Core operator."""
from __future__ import annotations

import argparse
from http.server import HTTPServer
from pathlib import Path
import sys

# Import the existing credential reader and fixed-route client, not Core.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aura_device_chat import ConversationError, _credential, _port, ask

from local_http import DemoHandler, ROOT


class PreviewHandler(DemoHandler):
    def same_host(self) -> bool:
        # Operating contract: direct browser connection, never a gateway.
        return super().same_host() and not any(
            name.lower() == "forwarded" or name.lower().startswith("x-forwarded-")
            for name in self.headers
        )

    def fail(self, status: int) -> None:
        self.json(status, {"error": "Yerel sohbet isteği tamamlanamadı."})


class LocalPreviewServer(HTTPServer):
    def handle_error(self, request: object, client_address: object) -> None:
        # A browser can stop waiting mid-response. Don't log request details.
        return


class PreviewParser(argparse.ArgumentParser):
    def error(self, _message: str) -> None:
        # A mistaken argument might contain the secret. Never echo it.
        self.print_usage(sys.stderr)
        self.exit(2, "Geçersiz seçenek. Yardım için --help kullan.\n")


def main() -> int:
    parser = PreviewParser(description="AURA: tek kullanıcılı yerel tarayıcı sohbet önizlemesi")
    parser.add_argument("--preview", action="store_true", required=True,
                        help="Yerel metin önizlemesini açıkça başlat")
    parser.add_argument("--core-port", type=_port, default=8000, help="Aynı makinede çalışan Core portu")
    # Default to an ephemeral port to avoid taking over the existing demo.
    args = parser.parse_args()
    try:
        credential = _credential()
        assets = {
            "/": ((ROOT / "preview.html").read_bytes(), "text/html"),
            "/demo.js": ((ROOT / "demo.js").read_bytes(), "text/javascript"),
            "/demo.css": ((ROOT / "demo.css").read_bytes(), "text/css"),
        }

        def reply(message: str) -> str:
            try:
                return ask(args.core_port, credential, message)
            except ConversationError:
                raise ValueError("Yerel metin uç noktası hazır değil.") from None

        with LocalPreviewServer(("127.0.0.1", 0), PreviewHandler) as server:
            server.assets = assets
            server.reply = reply
            print(f"AURA sohbet önizlemesi: http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except (KeyboardInterrupt, EOFError):
        return 0
    except ConversationError as error:
        print(f"Hata: {error}", file=sys.stderr)
        return 2
    except OSError:
        print("Yerel AURA sohbet önizlemesi başlatılamadı.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
