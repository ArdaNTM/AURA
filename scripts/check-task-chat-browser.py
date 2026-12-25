"""Authenticated built-renderer acceptance; synthetic fixtures, no real side effects."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "aura-ui"


def serve_core(port):
    import uvicorn
    from aura_core.application.communication_draft import install_communication_draft_policy
    from aura_core.application.composition import create_composed_app
    from aura_core.application.meeting_chat import install_meeting_draft_policy
    from aura_core.config.backend import BackendConfig
    from aura_core.config.kernel import KernelConfig
    from aura_core.config.logging import LoggingConfig
    from aura_core.config.runtime import RuntimeConfig
    from aura_core.kernel.runtime import AuraKernel
    from aura_core.mcp.gateway import MCPGateway

    class NoInference:
        def get_json(self, *_args, **_kwargs):
            return {"models": [{"name": "synthetic-browser-acceptance"}]}
        def post_json(self, *_args, **_kwargs):
            raise AssertionError("This deterministic acceptance flow must not call a model")

    runtime = RuntimeConfig(model="synthetic-browser-acceptance", runtime="mock")
    backend = BackendConfig()
    kernel = AuraKernel(KernelConfig(runtime=runtime, backend=backend, logging=LoggingConfig()))
    kernel.bootstrap()
    kernel.start()
    install_meeting_draft_policy(kernel, "local_owner")
    install_communication_draft_policy(kernel, "local_owner")
    gateway = MCPGateway(kernel.capability_registry, kernel.provider_registry,
                         kernel.permission_engine, event_bus=kernel.event_bus)
    app = create_composed_app(config=runtime, backend_config=backend, transport=NoInference(),
                              kernel=kernel, gateway=gateway, permission_engine=kernel.permission_engine)
    app.state.http_bearer_token = os.environ["AURA_API_BEARER_TOKEN"]
    app.state.http_principal_id = "local_owner"
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
    finally:
        kernel.stop()


def ports():
    with socket.socket() as first, socket.socket() as second:
        for sock in (first, second):
            sock.bind(("127.0.0.1", 0))
        return first.getsockname()[1], second.getsockname()[1]


def wait_http(url, worker):
    for _ in range(120):
        if worker.poll() is not None:
            raise RuntimeError("Acceptance server exited before startup")
        try:
            with urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Acceptance server did not start")


def verify_browser(chromium, origin):
    from playwright.sync_api import expect, sync_playwright
    calls = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chromium, headless=True,
                                               args=["--no-sandbox", "--disable-background-networking"])
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            page.route("**/*", lambda route: route.continue_()
                       if route.request.url.startswith(origin + "/") else route.abort())
            page.on("request", lambda request: calls.append((request.method, request.url)))
            page.goto(origin + "/", wait_until="domcontentloaded")
            box = page.get_by_role("textbox", name="AURA komutu")
            expect(box).to_be_enabled(timeout=10000)

            def chat(text):
                box.fill(text)
                with page.expect_response(lambda response: response.url == origin + "/api/tasks/plan",
                                          timeout=8000) as response:
                    box.press("Enter")
                assert response.value.ok
                expect(box).to_be_enabled(timeout=8000)
                return response.value.json()

            chat("18 ve 24 dakikayı topla, toplantının tarihini sor ve davet taslağı hazırla")
            reply = page.get_by_role("log").get_by_text("Toplam 42 dakika. Toplantı hangi tarihte?", exact=True)
            expect(reply).to_be_attached(timeout=7000)
            reply.scroll_into_view_if_needed(timeout=5000)
            expect(reply).to_be_visible(timeout=7000)
            expect(page.get_by_text("Gönderilmemiş davet taslağı", exact=True)).to_have_count(0)
            invalid = chat("31.02.2027")["meeting"]
            assert invalid["draft"] is None and invalid["continuation"]
            expect(page.get_by_text("Gönderilmemiş davet taslağı", exact=True)).to_have_count(0)
            chat("27.12.2026")
            expect(page.get_by_text("Gönderilmemiş davet taslağı", exact=True)).to_be_visible(timeout=7000)
            expect(page.get_by_text("Toplantı daveti · 2026-12-27 · 42 dakika")).to_be_visible()
            draft = page.get_by_role("textbox", name="Davet metni")
            draft.fill("Gündemi birlikte gözden geçirelim.")
            page.get_by_role("button", name="Metni taslağa kaydet").click()
            expect(page.get_by_role("button", name="Metni taslağa kaydet")).to_be_disabled()
            expect(draft).to_have_value("Gündemi birlikte gözden geçirelim.")
            page.get_by_text("Tarih veya hesap girdilerini düzelt", exact=True).click()
            page.get_by_label("Tarih", exact=True).fill("2026-12-28")
            page.get_by_role("button", name="Yalnız tarihi güncelle").click()
            expect(page.get_by_text("Toplantı daveti · 2026-12-28 · 42 dakika")).to_be_visible()
            expect(draft).to_have_value("Gündemi birlikte gözden geçirelim.")

            scoped = "Önce rapor taslağını hazırla; sonra onay verirsem Deniz'e gönder; asla dosyaları silme; raporu göndermekten vazgeçtim"
            review = chat(scoped)["review"]
            assert review["authorization_granted"] is False
            assert [(goal["constraints"]) for goal in review["goals"]] == [
                ["priority"], ["conditional", "priority"], ["prohibited"], ["withdrawn"],
            ]
            expect(page.get_by_text("asla dosyaları silme", exact=False).last).to_be_visible()
            expect(page.get_by_text("raporu göndermekten vazgeçtim", exact=False).last).to_be_visible()
            writes = [url.removeprefix(origin) for method, url in calls if method in {"POST", "PUT", "DELETE"}]
            assert writes.count("/api/tasks/plan") == 4, writes
            assert writes.count("/api/assistant/meeting-draft/revise") == 2, writes
            assert all(path in {"/api/tasks/plan", "/api/assistant/meeting-draft/revise"} for path in writes), writes
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--chromium", help="Optional compatible Chromium binary, otherwise use installed Playwright Chromium")
    parser.add_argument("--serve-core", type=int)
    args = parser.parse_args()
    if args.serve_core:
        serve_core(args.serve_core)
        return
    if not (UI / "dist/index.html").is_file():
        raise SystemExit("Build aura-ui first")
    core_port, ui_port = ports()
    origin = f"http://127.0.0.1:{ui_port}"
    with tempfile.TemporaryDirectory(prefix="aura-task-browser-") as directory:
        env = {key: value for key, value in os.environ.items() if not key.startswith(("AURA_", "VITE_"))}
        env.update(PYTHONPATH=str(ROOT / "core/src"), AURA_API_BEARER_TOKEN=secrets.token_urlsafe(34),
                   AURA_API_PRINCIPAL_ID="local_owner", AURA_DATA_DIR=directory, AURA_STORAGE_MODE="local",
                   AURA_CORE_PORT=str(core_port), AURA_UI_PORT=str(ui_port))
        with open(Path(directory) / "servers.log", "w+") as log:
            core = subprocess.Popen([sys.executable, __file__, "--serve-core", str(core_port)],
                                    cwd=directory, env=env, stdout=log, stderr=log)
            ui = subprocess.Popen(["node", "node_modules/vite/bin/vite.js", "preview", "--host", "127.0.0.1",
                                   "--port", str(ui_port), "--strictPort"], cwd=UI, env=env, stdout=log, stderr=log)
            try:
                wait_http(f"http://127.0.0.1:{core_port}/health", core)
                wait_http(origin + "/", ui)
                verify_browser(args.chromium, origin)
            except Exception:
                log.seek(0)
                print(log.read()[-2500:], file=sys.stderr)
                raise
            finally:
                for worker in (ui, core):
                    worker.terminate()
                    try:
                        worker.wait(5)
                    except subprocess.TimeoutExpired:
                        worker.kill()
                        worker.wait()
    print("PASS: browser -> guarded Vite proxy -> authenticated Core: calculation, missing date, editable unsent draft and scope")


if __name__ == "__main__":
    main()
