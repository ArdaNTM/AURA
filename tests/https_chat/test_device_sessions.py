"""Owner-initiated local registry and live HTTPS session expiry."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest

from test_gateway import conversation

ROOT = Path(__file__).resolve().parents[2]
GATEWAY = ROOT / "scripts/https_chat/gateway.py"
CORE_KEY = "aura-chat-" + "c" * 43
SESSION = re.compile(rb"aura-web-[A-Za-z0-9_-]{43}")


@unittest.skipUnless(sys.platform == "linux" and shutil.which("openssl"), "Needs Linux/openssl")
class Sessions(unittest.TestCase):
    def command(self, *args, tty=False):
        command = [sys.executable, "-B", str(GATEWAY), *map(str, args)]
        if not tty:
            return subprocess.run(command, capture_output=True, timeout=5)
        import errno
        import pty
        r, w = pty.openpty()
        try:
            child = subprocess.Popen(command, stdout=w, stderr=w)
        finally:
            os.close(w)
        try:
            child.wait(timeout=5)
            data = bytearray()
            while True:
                try:
                    piece = os.read(r, 1024)
                except OSError as exc:
                    if exc.errno != errno.EIO:
                        raise
                    break
                if not piece:
                    break
                data.extend(piece)
            self.assertEqual(child.returncode, 0, bytes(data))
            return SESSION.search(data).group().decode("ascii")
        finally:
            os.close(r)

    def test_seed_rotate_revoke_expire(self):
        import threading
        ready = threading.Event()
        ready.set()
        observed = []
        with tempfile.TemporaryDirectory() as td, conversation(ready, observe=observed.append) as core_port:
            d = Path(td)
            registry = d / "registry.json"
            init = ("init-sessions", "--registry", registry, "--account", "my-account")
            self.assertEqual(self.command(*init).returncode, 0)
            self.assertEqual(self.command(*init).returncode, 2)
            self.assertEqual(registry.stat().st_mode & 0o777, 0o600)
            def issue(device, **options):
                return self.command("issue-session", "--registry", registry, "--device", device, **options)
            self.assertEqual(issue("pc").returncode, 2, "token cannot be written to a pipe")
            pc = issue("pc", tty=True)
            tablet = issue("tablet", tty=True)
            saved = json.loads(registry.read_bytes())
            self.assertEqual(saved["account"], "my-account")
            self.assertNotIn(pc, registry.read_text())
            self.assertNotIn(tablet, registry.read_text())
            self.assertIn(hashlib.sha256(pc.encode()).hexdigest(), registry.read_text())
            self.assertTrue(all(time.time() + 3500 < item["expires"] < time.time() + 3700
                                for item in saved["sessions"]))
            cert, key = d / "tls.crt", d / "tls.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                 "-out", str(cert), "-keyout", str(key)], check=True, capture_output=True,
            )
            core_key = d / "core.key"
            core_key.write_text(CORE_KEY)
            core_key.chmod(0o600)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            context = ssl.create_default_context(cafile=str(cert))
            origin = f"https://127.0.0.1:{port}"
            command = [sys.executable, "-B", str(GATEWAY), "serve", "--cert", str(cert),
                       "--tls-key", str(key), "--devices", str(registry), "--core-key-file",
                       str(core_key), "--port", str(port), "--core-port", str(core_port)]
            with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                def request(token, path, body, *, stream=False, request_origin=None):
                    client = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=5)
                    try:
                        client.request("POST", path, body=json.dumps(body),
                                       headers={"Authorization": f"Bearer {token}", "Origin": request_origin or origin,
                                                "Content-Type": "application/json",
                                                **({"Accept": "application/x-ndjson"} if stream else {})})
                        with client.getresponse() as response:
                            raw = response.read()
                            return response.status, (
                                [json.loads(line) for line in raw.splitlines()] if stream and response.status == 200
                                else json.loads(raw)
                            )
                    finally:
                        client.close()
                def chat(token):
                    return request(token, "/chat/reply", {"message": "selam"})[0]
                try:
                    deadline = time.monotonic() + 5
                    while True:
                        try:
                            self.assertEqual(chat(pc), 200)
                            break
                        except ConnectionRefusedError:
                            if time.monotonic() >= deadline:
                                raise
                            time.sleep(.05)
                    self.assertEqual(chat(tablet), 200)
                    self.assertEqual(request(tablet, "/chat/saved/list", {})[0], 404)
                    self.assertEqual(request(tablet, "/chat/tasks/list", {})[0], 404)
                    session_path = "/chat/device-sessions/list"
                    logout_path = "/chat/device-sessions/revoke-current"
                    original_registry = registry.read_bytes()
                    status, metadata = request(pc, session_path, {})
                    self.assertEqual(status, 200)
                    self.assertEqual(set(metadata), {"devices"})
                    self.assertEqual(metadata["devices"], [
                        {"device": entry["device"], "expires": entry["expires"], "current": entry["device"] == "pc"}
                        for entry in saved["sessions"]
                    ])
                    self.assertNotIn(pc, json.dumps(metadata))
                    self.assertNotIn(hashlib.sha256(tablet.encode()).hexdigest(), json.dumps(metadata))
                    self.assertEqual(request(tablet, session_path, {})[1]["devices"][0]["device"], "tablet")
                    self.assertEqual(request(pc, session_path, {"account": "other-account"})[0], 422)
                    self.assertEqual(request(pc, "/chat/device-sessions/revoke", {"device": "tablet"})[0], 404)
                    self.assertEqual(registry.read_bytes(), original_registry)
                    output = d / "private-keys"
                    output.mkdir(mode=0o700)
                    pc_key = output / "pc.key"
                    link = output / "link.key"
                    link.symlink_to(registry)
                    issue_file = ("issue-session", "--registry", registry, "--device", "pc", "--key-file")
                    self.assertEqual(self.command(*issue_file, link).returncode, 2)
                    self.assertTrue(link.is_symlink())
                    self.assertEqual(registry.read_bytes(), original_registry)
                    public = d / "not-private"
                    public.mkdir(mode=0o755)
                    self.assertEqual(self.command(*issue_file, public / "pc.key").returncode, 2)
                    self.assertEqual(registry.read_bytes(), original_registry)
                    provisioned = self.command(*issue_file, pc_key)
                    self.assertEqual(provisioned.returncode, 0, provisioned.stderr)
                    raw_key = pc_key.read_bytes()
                    self.assertRegex(raw_key.rstrip(), SESSION)
                    self.assertEqual(pc_key.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(pc_key.stat().st_nlink, 1)
                    self.assertNotRegex(provisioned.stdout + provisioned.stderr, SESSION)
                    self.assertNotIn(raw_key.rstrip(), registry.read_bytes())
                    current_registry = registry.read_bytes()
                    self.assertEqual(self.command(*issue_file, pc_key).returncode, 2)
                    self.assertEqual(pc_key.read_bytes(), raw_key)
                    self.assertEqual(registry.read_bytes(), current_registry)
                    self.assertEqual(set(output.iterdir()), {pc_key, link})
                    newer = raw_key.decode("ascii").strip()
                    self.assertEqual(chat(pc), 401)
                    self.assertEqual(request(pc, session_path, {})[0], 401)
                    self.assertEqual(request(newer, session_path, {})[0], 200)
                    self.assertEqual(chat(newer), 200)
                    self.assertEqual(chat(tablet), 200)
                    self.assertEqual(self.command("revoke-session", "--registry", registry,
                                                  "--device", "pc").returncode, 0)
                    self.assertEqual(chat(newer), 401)
                    self.assertEqual(request(newer, session_path, {})[0], 401)
                    self.assertEqual(request(tablet, session_path, {})[1]["devices"][0]["device"], "tablet")
                    self.assertEqual(len(request(tablet, session_path, {})[1]["devices"]), 1)
                    self.assertEqual(chat(tablet), 200)
                    self.assertEqual(request(tablet, logout_path, {}, request_origin="https://elsewhere.invalid")[0], 403)
                    self.assertEqual(request(tablet, logout_path, {"device": "pc"})[0], 422)
                    self.assertEqual(request(tablet, logout_path, {"account": "other-account"})[0], 422)
                    from concurrent.futures import ThreadPoolExecutor
                    revoked = issue("secondary", tty=True)
                    before_lock = registry.read_bytes()
                    import fcntl
                    with (d / "registry.json.lock").open("rb") as lock:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        self.assertEqual(request(revoked, logout_path, {})[0], 503)
                        self.assertEqual(registry.read_bytes(), before_lock)
                    # Two copies of the same key cannot both mutate the registry.
                    with ThreadPoolExecutor(max_workers=2) as pool:
                        statuses = [result[0] for result in pool.map(
                            lambda _: request(revoked, logout_path, {}), range(2))]
                    self.assertIn(200, statuses)
                    self.assertTrue(all(result in {200, 401, 503} for result in statuses), statuses)
                    self.assertEqual(statuses.count(200), 1)
                    self.assertEqual(chat(revoked), 401)
                    self.assertEqual(request(revoked, logout_path, {})[0], 401)
                    self.assertEqual(chat(tablet), 200)
                    # The Owner can recover access from a lost device without
                    # interrupting the one held credential or adding an HTTP admin route.
                    keep_key = output / "tablet.key"
                    keep_key.write_text(tablet + "\n")
                    keep_key.chmod(0o600)
                    work = issue("work-pc", tty=True)
                    phone = issue("phone", tty=True)
                    retain = ("retain-session", "--registry", registry, "--keep-device", "tablet", "--keep-key-file")
                    before_review = registry.read_bytes()
                    self.assertEqual(self.command(*retain, pc_key).returncode, 2)
                    self.assertEqual(self.command(*retain, link).returncode, 2)
                    review = self.command(*retain, keep_key)
                    self.assertEqual(review.returncode, 0, review.stderr)
                    self.assertNotRegex(review.stdout + review.stderr, SESSION)
                    plan = json.loads(review.stdout)
                    self.assertEqual(plan["status"], "review_required")
                    self.assertEqual(plan["revoke_devices"], ["phone", "work-pc"])
                    self.assertEqual(registry.read_bytes(), before_review)
                    self.assertEqual(chat(work), 200)
                    self.assertEqual(chat(phone), 200)
                    phone2 = issue("phone", tty=True)
                    current_review = registry.read_bytes()
                    self.assertEqual(self.command(*retain, keep_key, "--approve-sha256", plan["review_sha256"]).returncode, 2)
                    self.assertEqual(registry.read_bytes(), current_review)
                    self.assertEqual(chat(phone2), 200)
                    fresh = json.loads(self.command(*retain, keep_key).stdout)
                    with (d / "registry.json.lock").open("rb") as lock:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        self.assertEqual(self.command(*retain, keep_key, "--approve-sha256", fresh["review_sha256"]).returncode, 2)
                    self.assertEqual(registry.read_bytes(), current_review)
                    finished = self.command(*retain, keep_key, "--approve-sha256", fresh["review_sha256"])
                    self.assertEqual(finished.returncode, 0, finished.stderr)
                    self.assertEqual(json.loads(finished.stdout), {"status": "other_sessions_revoked",
                                                                  "keep_device": "tablet", "revoke_count": 2})
                    self.assertEqual(chat(work), 401)
                    self.assertEqual(chat(phone2), 401)
                    self.assertEqual(chat(tablet), 200)
                    self.assertEqual(json.loads(self.command(*retain, keep_key).stdout)["status"], "no_other_sessions")
                    # Atomically simulate clock reaching this session's expiry.
                    expired = json.loads(registry.read_bytes())
                    expired["sessions"][0]["expires"] = int(time.time()) - 1
                    replacement = d / "expired"
                    replacement.write_text(json.dumps(expired))
                    replacement.chmod(0o600)
                    replacement.replace(registry)
                    self.assertEqual(chat(tablet), 401)
                    self.assertEqual(request(tablet, session_path, {})[0], 401)
                    self.assertEqual(request(tablet, logout_path, {})[0], 401)
                    self.assertEqual(self.command(*retain, keep_key).returncode, 2)
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=5)


            directory = d / "saved"
            directory.mkdir(mode=0o700)
            tasks_dir = d / "tasks"
            tasks_dir.mkdir(mode=0o700)
            handover = json.loads(registry.read_bytes())
            stock = os.environ.get("AURA_GATEWAY_STOCK_WEB_BUNDLE")
            saved_command = command + ["--saved-chat-dir", str(directory), "--tasks-dir", str(tasks_dir)]
            if stock:
                saved_command.extend(("--stock-web-bundle", stock, "--stock-web-sha256",
                                      hashlib.sha256(Path(stock).read_bytes()).hexdigest(),
                                      "--stock-web-commit", os.environ["AURA_GATEWAY_STOCK_WEB_COMMIT"]))
            with subprocess.Popen(saved_command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                def install(record):
                    replacement = d / "next.json"
                    replacement.write_text(json.dumps(record))
                    replacement.chmod(0o600)
                    replacement.replace(registry)
                now = int(time.time())
                def issue_record(account, *tokens):
                    return {"version": 1, "account": account, "sessions": [
                        {"device": "device-" + str(i), "digest": hashlib.sha256(token.encode()).hexdigest(),
                         "expires": now + 1800} for i, token in enumerate(tokens)]}
                def snippet(token, operation, body=None):
                    return request(token, "/chat/saved/" + operation, {} if body is None else body)
                def task(token, operation, body=None):
                    return request(token, "/chat/tasks/" + operation, {} if body is None else body)
                install(issue_record("my-account", pc, tablet))
                try:
                    deadline = time.monotonic() + 5
                    while True:
                        try:
                            self.assertEqual(snippet(pc, "list"), (200, {"snippets": []}))
                            break
                        except ConnectionRefusedError:
                            if time.monotonic() >= deadline:
                                raise
                            time.sleep(.05)
                    self.assertEqual(chat(pc), 200)
                    self.assertEqual(list(directory.iterdir()), [], "no automatic conversation capture")
                    self.assertEqual(snippet(pc, "list", {"account": "victim"})[0], 422)
                    self.assertEqual(snippet(pc, "save", {"message": "selam", "answer": tablet})[0], 422)
                    if stock and (chrome := os.environ.get("AURA_GATEWAY_CHROMIUM")):
                        from playwright.sync_api import sync_playwright
                        with sync_playwright() as pw:
                            browser = pw.chromium.launch(executable_path=chrome, args=["--no-sandbox"])
                            with browser.new_context(ignore_https_errors=True, viewport={"width": 1280, "height": 900}) as first, \
                                    browser.new_context(ignore_https_errors=True, viewport={"width": 390, "height": 844}) as second:
                                page = first.new_page()
                                session_calls = []
                                page.on("request", lambda event: session_calls.append(event.url)
                                        if event.url.endswith(session_path) else None)
                                page.goto(origin + "/cihaz")
                                page.get_by_label("Bu cihazın sohbet anahtarı").fill(pc)
                                page.get_by_label("Mesajın").fill("İki cihaz için sentetik Merhaba")
                                page.get_by_role("button", name="Gönder").click()
                                save = page.get_by_role("button", name="Bu konuşma parçasını kaydet")
                                save.wait_for()
                                self.assertEqual(list(directory.iterdir()), [])
                                save.click()
                                page.get_by_text("Bu konuşma parçası kaydedildi.", exact=True).wait_for()
                                self.assertEqual(session_calls, [])
                                page.get_by_text("Cihaz oturumları", exact=True).click()
                                self.assertEqual(session_calls, [])
                                page.get_by_role("button", name="Cihaz oturumlarını getir").click()
                                view = page.get_by_role("list", name="Etkin cihazlar")
                                view.get_by_text("device-0 (Bu cihaz)", exact=True).wait_for()
                                view.get_by_text("device-1", exact=True).wait_for()
                                self.assertEqual(len(session_calls), 1)
                                tablet_page = second.new_page()
                                tablet_page.goto(origin + "/cihaz")
                                tablet_page.get_by_label("Bu cihazın sohbet anahtarı").fill(tablet)
                                tablet_page.get_by_text("Cihaz oturumları", exact=True).click()
                                tablet_page.get_by_role("button", name="Cihaz oturumlarını getir").click()
                                tablet_page.get_by_role("list", name="Etkin cihazlar").get_by_text(
                                    "device-1 (Bu cihaz)", exact=True).wait_for()
                                sent_before = len(observed)
                                page.get_by_role("button", name="Görev listesini aç").click()
                                page.get_by_text("Henüz görev yok.", exact=True).wait_for()
                                page.get_by_text("Bir görev planını listeye ekle", exact=True).click()
                                page.get_by_label("Her satıra bir görev yaz (2–12 görev)").fill(
                                    "Oracle adayını aç\nTürkçe sonucu incele")
                                page.get_by_role("button", name="Planı incele").click()
                                review = page.get_by_role("region", name="İncelenen görev planı")
                                review.get_by_text("Türkçe sonucu incele", exact=True).wait_for()
                                self.assertEqual(task(tablet, "list"), (200, {"tasks": []}))
                                page.get_by_role("button", name="Plan onayından vazgeç").click()
                                review.wait_for(state="hidden")
                                self.assertEqual(task(tablet, "list"), (200, {"tasks": []}))
                                page.get_by_role("button", name="Planı incele").click()
                                page.get_by_role("button", name="İncelenen planı listeye ekle").click()
                                page.get_by_text("İncelenen görevlerin tamamı eklendi.", exact=True).wait_for()
                                tablet_page.get_by_role("button", name="Görev listesini aç").click()
                                tablet_page.get_by_text("Türkçe sonucu incele", exact=False).wait_for()
                                titles = ["Oracle adayını aç", "Türkçe sonucu incele"]
                                batch_rows = task(tablet, "list")[1]["tasks"]
                                self.assertEqual([row["title"] for row in batch_rows], titles)
                                self.assertEqual(task(pc, "create-list", {"titles": titles})[0], 409)
                                self.assertEqual(task(pc, "create-list", {"titles": ["Geçerli", tablet]})[0], 422)
                                self.assertEqual(task(tablet, "list"), (200, {"tasks": batch_rows}))
                                calls = []
                                page.on("request", lambda req: calls.append(req.post_data)
                                        if req.url.endswith("/chat/tasks/set-list-status") else None)
                                page.get_by_role("button", name="Birden çok görevi tamamla").click()
                                for title in titles:
                                    page.get_by_role("checkbox", name=title).check()
                                page.get_by_role("button", name="Durum değişikliğini incele").click()
                                page.get_by_role("group", name="İncelenen görev durumları").get_by_text(titles[0]).wait_for()
                                self.assertEqual(calls, [])
                                self.assertEqual(task(tablet, "list"), (200, {"tasks": batch_rows}))
                                page.get_by_role("button", name="Seçilen görevleri tamamla").click()
                                page.get_by_text("İncelenen görevlerin durumları birlikte güncellendi.", exact=True).wait_for()
                                self.assertEqual(len(calls), 1)
                                tablet_page.get_by_role("button", name="Görev listesini yenile").click()
                                tablet_page.get_by_role("button", name="Birden çok görevi yeniden aç").click()
                                for title in titles:
                                    tablet_page.get_by_role("checkbox", name=title).check()
                                tablet_page.get_by_role("button", name="Durum değişikliğini incele").click()
                                row = batch_rows[1]
                                change = {"id": row["id"], "previous_title": row["title"], "title": "Güncel başlık"}
                                self.assertEqual(task(pc, "rename", change)[0], 200)
                                tablet_page.get_by_role("button", name="Seçilen görevleri yeniden aç").click()
                                tablet_page.get_by_text("Hiçbir durum değiştirilmedi.", exact=False).wait_for()
                                self.assertTrue(all(row["completed"] for row in task(pc, "list")[1]["tasks"]))
                                self.assertEqual(len(observed), sent_before)
                                for row in batch_rows:
                                    self.assertEqual(task(pc, "delete", {"id": row["id"]})[0], 200)
                                tablet_page.get_by_role("button", name="Kayıtlı konuşma parçalarını aç").click()
                                tablet_page.get_by_text("Sen: İki cihaz için sentetik Merhaba", exact=True).wait_for()
                                tablet_page.get_by_role("button", name="Sonraki mesaja alıntı ekle").click()
                                preview = tablet_page.get_by_role("region", name="Seçilen kayıtlı alıntılar")
                                preview.get_by_text("Sen: İki cihaz için sentetik Merhaba", exact=True).wait_for()
                                tablet_page.get_by_role("button", name="1. alıntıyı kaldır").click()
                                preview.wait_for(state="hidden")
                                additional = {"message": "İkinci cihaz notu", "answer": "Bir sonraki adımı kaydettik."}
                                self.assertEqual(snippet(pc, "save", additional), (200, {"ok": True}))
                                tablet_page.get_by_role("button", name="Kayıtlı konuşma parçalarını aç").click()
                                first_clip = tablet_page.locator("li").filter(has_text="Sen: İki cihaz için sentetik Merhaba")
                                second_clip = tablet_page.locator("li").filter(has_text="Sen: İkinci cihaz notu")
                                second_clip.get_by_role("button", name="Sonraki mesaja alıntı ekle").click()
                                first_clip.get_by_role("button", name="Sonraki mesaja alıntı ekle").click()
                                preview.get_by_text("Sen: İkinci cihaz notu", exact=True).wait_for()
                                preview.get_by_text("Sen: İki cihaz için sentetik Merhaba", exact=True).wait_for()
                                tablet_page.get_by_label("Mesajın").fill("İki kaydı özetle")
                                tablet_page.get_by_role("button", name="Gönder").click()
                                tablet_page.get_by_role("button", name="Bu konuşma parçasını kaydet").wait_for()
                                preview.wait_for(state="hidden")
                                self.assertEqual(observed[-1][-1]["content"], "İki kaydı özetle")
                                self.assertEqual([x["message"] for x in json.loads(observed[-1][-2]["content"])["alıntılar"]],
                                                 ["İkinci cihaz notu", "İki cihaz için sentetik Merhaba"])
                                self.assertEqual(len(snippet(tablet, "list")[1]["snippets"]), 2)
                                tablet_page.get_by_label("Mesajın").fill("Alıntısız yeni mesaj")
                                tablet_page.get_by_role("button", name="Gönder").click()
                                tablet_page.get_by_role("button", name="Bu konuşma parçasını kaydet").nth(1).wait_for()
                                self.assertEqual(len(observed[-1]), 2, "clips are one-shot")
                                old = next(row for row in snippet(pc, "list")[1]["snippets"] if row["message"] == additional["message"])
                                second_clip.get_by_role("button", name="Kaydı düzelt").click()
                                second_clip.get_by_label("Kayıttaki yanıt").fill("Güncel durum yazıldı.")
                                second_clip.get_by_role("button", name="Düzeltilmiş kaydı incele").click()
                                self.assertIn(old, snippet(pc, "list")[1]["snippets"])
                                second_clip.get_by_role("button", name="Düzeltilmiş kayıtla değiştir").click()
                                tablet_page.get_by_text("Konuşma kaydı düzeltildi.", exact=False).wait_for()
                                page.get_by_role("button", name="Kayıtlı konuşma parçalarını aç").click()
                                page.get_by_text("AURA: Güncel durum yazıldı.", exact=True).wait_for()
                                fresh = next(row for row in snippet(pc, "list")[1]["snippets"] if row["message"] == additional["message"])
                                self.assertNotEqual(fresh["id"], old["id"])
                                self.assertEqual(snippet(pc, "replace", old)[0], 409)
                                tablet_page.get_by_role("button", name="Kayıtlı konuşma parçalarını aç").click()
                                tablet_page.get_by_text("AURA: Güncel durum yazıldı.", exact=True).wait_for()
                                for _ in range(2):
                                    tablet_page.get_by_role("button", name="Bu kaydı sil").first.click()
                                    tablet_page.get_by_text("Konuşma kaydı silindi.", exact=True).wait_for()
                                self.assertEqual(snippet(pc, "list"), (200, {"snippets": []}))
                                page.get_by_role("button", name="Görev listesini yenile").click()
                                page.get_by_label("Görev başlığı").fill("Türkçe cihaz görevi")
                                page.get_by_role("button", name="Görev ekle").click()
                                page.get_by_text("Görev eklendi.", exact=True).wait_for()
                                tablet_page.get_by_role("button", name="Görev listesini aç").click()
                                tablet_page.get_by_text("Türkçe cihaz görevi", exact=False).wait_for()
                                tablet_page.get_by_role("button", name="Tamamlandı işaretle").click()
                                tablet_page.get_by_text("Görev tamamlandı.", exact=True).wait_for()
                                page.get_by_role("button", name="Görev listesini yenile").click()
                                page.get_by_text("(Tamamlandı)", exact=True).wait_for()
                                page.get_by_role("button", name="Görevi yeniden aç").click()
                                page.get_by_text("Görev yeniden açıldı.", exact=True).wait_for()
                                tablet_page.get_by_role("button", name="Görev listesini yenile").click()
                                tablet_page.get_by_text("(Açık)", exact=True).wait_for()
                                tablet_page.get_by_role("button", name="Görevi sil").click()
                                tablet_page.get_by_text("Görev silindi.", exact=True).wait_for()
                                self.assertEqual(task(pc, "list"), (200, {"tasks": []}))
                                other = issue("temp-browser", tty=True)
                                page.get_by_role("button", name="Anahtarı ve sohbeti temizle").click()
                                page.get_by_label("Görev başlığı").wait_for(state="hidden")
                                view.wait_for(state="hidden")
                                self.assertEqual(chat(pc), 200, "clearing a page is not a server-side logout")
                                page.get_by_label("Bu cihazın sohbet anahtarı").fill(other)
                                page.get_by_text("Cihaz oturumları", exact=True).click()
                                page.get_by_role("button", name="Cihaz oturumlarını getir").click()
                                page.get_by_role("button", name="Bu cihazın oturumunu kapat").click()
                                page.get_by_role("button", name="Vazgeç").click()
                                self.assertEqual(chat(other), 200)
                                page.get_by_role("button", name="Bu cihazın oturumunu kapat").click()
                                page.get_by_role("button", name="Anahtarımı iptal et").click()
                                page.get_by_text("Bu cihazın oturumu sunucuda kapatıldı. Diğer cihazlar etkilenmedi.",
                                                 exact=True).wait_for()
                                self.assertEqual(page.get_by_label("Bu cihazın sohbet anahtarı").input_value(), "")
                                self.assertEqual(chat(other), 401)
                                tablet_page.get_by_role("button", name="Cihaz oturumlarını getir").click()
                                tablet_view = tablet_page.get_by_role("list", name="Etkin cihazlar")
                                tablet_view.get_by_text("device-1 (Bu cihaz)", exact=True).wait_for()
                                self.assertEqual(tablet_view.get_by_text("temp-browser", exact=True).count(), 0)
                                self.assertEqual(chat(tablet), 200)
                            browser.close()
                    for invalid in (["Yalnız"], ["A", "A"], ["Geçerli", tablet], ["A", 2],
                                    ["Geçerli", "satır\nsonu"], [str(i) for i in range(13)]):
                        self.assertEqual(task(pc, "create-list", {"titles": invalid})[0], 422)
                    self.assertEqual(task(tablet, "list"), (200, {"tasks": []}))
                    batch = {"titles": ["Önce aç", "Sonra incele"]}
                    status, payload = task(pc, "create-list", batch)
                    self.assertEqual(status, 200)
                    rows = payload["tasks"]
                    self.assertEqual([row["title"] for row in rows], batch["titles"])
                    self.assertEqual(task(tablet, "create-list", {"titles": ["Ek kayıt", "Sonra incele"]})[0], 409)
                    self.assertEqual(task(tablet, "list"), (200, {"tasks": rows}))
                    reviews = [{k: row[k] for k in ("id", "title")} for row in rows]
                    close = {"reviews": reviews, "completed": True}
                    for invalid in ({**close, "completed": 1}, {**close, "account": "other-account"},
                                    {**close, "reviews": [reviews[0], reviews[0]]},
                                    {**close, "reviews": [reviews[0], {**reviews[1], "title": tablet}]}):
                        self.assertEqual(task(pc, "set-list-status", invalid)[0], 422)
                    replaced = {**close, "reviews": [reviews[0], {**reviews[1], "id": "0" * 32}]}
                    self.assertEqual(task(pc, "set-list-status", replaced)[0], 409)
                    self.assertEqual(task(tablet, "list"), (200, {"tasks": rows}))
                    closed = [{**row, "completed": True} for row in rows]
                    self.assertEqual(task(pc, "set-list-status", close), (200, {"tasks": closed}))
                    self.assertEqual(task(tablet, "set-list-status", close)[0], 409)
                    self.assertEqual(task(tablet, "list"), (200, {"tasks": closed}))
                    self.assertEqual(task(tablet, "set-list-status", {**close, "completed": False}), (200, {"tasks": rows}))
                    for row in rows:
                        self.assertEqual(task(pc, "delete", {"id": row["id"]})[0], 200)
                    self.assertEqual(task(pc, "create", {"title": tablet})[0], 422)
                    self.assertEqual(task(pc, "create", {"title": "Gizli görev", "account": "other-account"})[0], 422)
                    self.assertEqual(task(pc, "create", {"title": "geçersiz\nbaşlık"})[0], 422)
                    result, data = task(pc, "create", {"title": "Ödev hazırlığı"})
                    self.assertEqual(result, 200)
                    self.assertEqual(len(data["tasks"]), 1)
                    task_id = data["tasks"][0]["id"]
                    self.assertEqual(task(tablet, "list"),
                                     (200, {"tasks": [{"id": task_id, "title": "Ödev hazırlığı", "completed": False}]}))
                    self.assertEqual([path.stat().st_mode & 0o777 for path in tasks_dir.iterdir()], [0o600])
                    self.assertEqual(task(tablet, "complete", {"id": task_id})[1]["tasks"][0]["completed"], True)
                    self.assertEqual(task(tablet, "complete", {"id": task_id})[1]["tasks"][0]["completed"], True)
                    self.assertEqual(task(pc, "reopen", {"id": task_id, "account": "other-account"})[0], 422)
                    self.assertEqual(task(pc, "reopen", {"id": "0" * 32})[0], 404)
                    reopened = {"id": task_id, "title": "Ödev hazırlığı", "completed": False}
                    self.assertEqual(task(pc, "reopen", {"id": task_id}), (200, {"tasks": [reopened]}))
                    self.assertEqual(task(pc, "reopen", {"id": task_id}), (200, {"tasks": [reopened]}))
                    self.assertEqual(task(tablet, "list"), (200, {"tasks": [reopened]}))
                    change = {"id": task_id, "previous_title": reopened["title"], "title": "Güncel ödev"}
                    renamed = {**reopened, "title": change["title"]}
                    self.assertEqual(task(pc, "rename", {**change, "title": tablet})[0], 422)
                    self.assertEqual(task(pc, "rename", {**change, "account": "other-account"})[0], 422)
                    self.assertEqual(task(pc, "rename", change), (200, {"tasks": [renamed]}))
                    self.assertEqual(task(tablet, "rename", {**change, "title": "Eski düzenleme"})[0], 409)
                    self.assertEqual(task(tablet, "list"), (200, {"tasks": [renamed]}))
                    turn = {"message": "Merhaba", "answer": "Merhaba, nasıl yardımcı olayım?"}
                    self.assertEqual(snippet(pc, "save", turn), (200, {"ok": True}))
                    self.assertEqual([path.stat().st_mode & 0o777 for path in directory.iterdir()], [0o600])
                    status, payload = snippet(tablet, "list")
                    self.assertEqual(status, 200)
                    self.assertEqual(len(payload["snippets"]), 1)
                    entry = payload["snippets"][0]
                    self.assertEqual(entry, {"id": entry["id"], **turn})
                    context_request = {"message": "Devam edelim mi?", "saved_clip_id": entry["id"]}
                    self.assertEqual(request(tablet, "/chat/reply", context_request)[0], 422, "requires streaming")
                    self.assertEqual(request(tablet, "/chat/reply", {**context_request, "saved_clip": turn},
                                             stream=True)[0], 422, "cannot submit a forged stored clip")
                    self.assertEqual(request(tablet, "/chat/reply", context_request, stream=True)[1][-1], {"done": True})
                    self.assertEqual(json.loads(observed[-1][-2]["content"]), {"alıntı": turn})
                    self.assertEqual(observed[-1][-1], {"role": "user", "content": context_request["message"]})
                    other = {"message": "Bütçe 200 lira", "answer": "Taslağı kaydettim."}
                    self.assertEqual(snippet(pc, "save", other), (200, {"ok": True}))
                    other_id = next(x["id"] for x in snippet(tablet, "list")[1]["snippets"] if x["message"] == other["message"])
                    batch = {"message": "İki konuyu birleştir", "saved_clip_ids": [other_id, entry["id"]]}
                    self.assertEqual(request(tablet, "/chat/reply", batch, stream=True)[1][-1], {"done": True})
                    self.assertEqual(json.loads(observed[-1][-2]["content"]), {"alıntılar": [other, turn]})
                    self.assertEqual(observed[-1][-1]["content"], batch["message"])
                    count = len(observed)
                    for selection in (None, [], [other_id, other_id], [other_id] * 4, [other_id, {"id": other_id}]):
                        self.assertEqual(request(tablet, "/chat/reply", {**batch, "saved_clip_ids": selection}, stream=True)[0], 422)
                    self.assertEqual(request(tablet, "/chat/reply", batch)[0], 422)
                    self.assertEqual(request(tablet, "/chat/reply", {**batch, "saved_clip_id": other_id}, stream=True)[0], 422)
                    oversized = {"message": "A" * 3000, "answer": "B" * 5500}
                    self.assertEqual(snippet(pc, "save", oversized), (200, {"ok": True}))
                    large_id = next(x["id"] for x in snippet(tablet, "list")[1]["snippets"] if x["message"] == oversized["message"])
                    self.assertEqual(request(tablet, "/chat/reply", {**batch, "saved_clip_ids": [other_id, large_id]}, stream=True)[0], 422)
                    self.assertEqual(snippet(pc, "delete", {"id": large_id}), (200, {"ok": True}))
                    self.assertEqual(snippet(pc, "delete", {"id": other_id}), (200, {"ok": True}))
                    self.assertEqual(request(tablet, "/chat/reply", batch, stream=True)[0], 404, "missing clip rejects the whole selection")
                    self.assertEqual(len(observed), count)
                    hits = len(observed)
                    install(issue_record("other-account", tablet))
                    self.assertEqual(request(pc, session_path, {})[0], 401)
                    self.assertEqual(len(request(tablet, session_path, {})[1]["devices"]), 1)
                    self.assertEqual(task(pc, "reopen", {"id": task_id})[0], 401)
                    self.assertEqual(task(pc, "rename", change)[0], 401)
                    self.assertEqual(task(tablet, "rename", change)[0], 404)
                    self.assertEqual(task(tablet, "reopen", {"id": task_id})[0], 404)
                    self.assertEqual(request(tablet, "/chat/reply", context_request, stream=True)[0], 404)
                    self.assertEqual(len(observed), hits)
                    self.assertEqual(snippet(tablet, "list"), (200, {"snippets": []}))
                    self.assertEqual(task(tablet, "list"), (200, {"tasks": []}))
                    self.assertEqual(task(tablet, "delete", {"id": task_id})[0], 404)
                    self.assertEqual(snippet(tablet, "delete", {"id": entry["id"]})[0], 404)
                    install({"device_sha256": [hashlib.sha256(tablet.encode()).hexdigest()]})
                    self.assertEqual(chat(tablet), 200)
                    before_legacy_logout = registry.read_bytes()
                    self.assertEqual(request(tablet, logout_path, {})[0], 401)
                    self.assertEqual(registry.read_bytes(), before_legacy_logout)
                    self.assertEqual(request(tablet, session_path, {})[0], 401)
                    self.assertEqual(snippet(tablet, "list")[0], 401)
                    self.assertEqual(task(tablet, "list")[0], 401)
                    hits = len(observed)
                    self.assertEqual(request(tablet, "/chat/reply", context_request, stream=True)[0], 401)
                    self.assertEqual(len(observed), hits)
                    install(handover)
                    self.assertEqual(snippet(tablet, "list")[0], 401)
                    self.assertEqual(task(tablet, "list")[0], 401)
                    self.assertEqual(request(tablet, "/chat/reply", context_request, stream=True)[0], 401)
                    self.assertEqual(len(observed), hits)
                    install(issue_record("my-account", pc, tablet))
                    self.assertEqual(snippet(tablet, "delete", {"id": entry["id"]}), (200, {"ok": True}))
                    self.assertEqual(request(tablet, "/chat/reply", context_request, stream=True)[0], 404)
                    self.assertEqual(len(observed), hits)
                    self.assertEqual(snippet(pc, "list"), (200, {"snippets": []}))
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=5)

            with subprocess.Popen(saved_command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                try:
                    deadline = time.monotonic() + 5
                    while True:
                        try:
                            self.assertEqual(task(tablet, "list"),
                                             (200, {"tasks": [renamed]}))
                            break
                        except ConnectionRefusedError:
                            if time.monotonic() >= deadline:
                                raise
                            time.sleep(.05)
                    self.assertEqual(task(tablet, "delete", {"id": task_id}), (200, {"tasks": []}))
                    self.assertEqual(task(pc, "list"), (200, {"tasks": []}))
                    self.assertEqual(request(tablet, logout_path, {}), (200, {"ok": True}))
                    self.assertEqual(task(tablet, "list")[0], 401)
                    self.assertEqual(task(pc, "list"), (200, {"tasks": []}))
                    self.assertEqual(registry.stat().st_mode & 0o777, 0o600)
                    self.assertEqual([row["digest"] for row in json.loads(registry.read_bytes())["sessions"]],
                                     [hashlib.sha256(pc.encode()).hexdigest()])
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=5)

            with subprocess.Popen(saved_command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as gateway:
                try:
                    deadline = time.monotonic() + 5
                    while True:
                        try:
                            self.assertEqual(chat(tablet), 401, "the old key is rejected after restart")
                            break
                        except ConnectionRefusedError:
                            if time.monotonic() >= deadline:
                                raise
                            time.sleep(.05)
                    self.assertEqual(task(pc, "list"), (200, {"tasks": []}))
                    self.assertEqual(chat(pc), 200)
                finally:
                    gateway.terminate()
                    gateway.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
