"""Start the opt-in AURA Turkish chat demo, using only fixed test replies."""
from __future__ import annotations

import argparse
from http.server import HTTPServer

from local_http import DemoHandler, ROOT


def main() -> None:
    parser = argparse.ArgumentParser(description="AURA: sadece yerel, sabit Türkçe sohbet demosu")
    parser.add_argument("--demo", action="store_true", required=True, help="Test kipini açıkça başlat")
    parser.add_argument("--port", type=int, default=5281, help="0 verilirse boş yerel port seçilir")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Port 0–65535 arasında olmalı.")
    assets = {
        "/": ((ROOT / "index.html").read_bytes(), "text/html"),
        "/demo.js": ((ROOT / "demo.js").read_bytes(), "text/javascript"),
        "/demo.css": ((ROOT / "demo.css").read_bytes(), "text/css"),
    }
    try:
        from core_fixture import isolated_reply
    except ImportError:
        parser.exit(2, "AURA Core ve kilitli bağımlılıklarıyla çalıştır. README'ye bak.\n")
    try:
        with isolated_reply() as reply, HTTPServer(("127.0.0.1", args.port), DemoHandler) as server:
            server.assets = assets
            server.reply = reply
            print(f"AURA sohbet demosu: http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError):
        parser.exit(2, "Yerel AURA sohbet demosu başlatılamadı.\n")


if __name__ == "__main__":
    main()
