"""Authenticated native PostgreSQL task CRUD in an opt-in disposable fixture."""
import asyncio
from contextlib import contextmanager, closing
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
import threading
import time
import unittest

from test_gateway import conversation

ROOT = Path(__file__).resolve().parents[2]
PG_BIN = os.environ.get("AURA_TEST_POSTGRES_BIN")
PG_SHARE = os.environ.get("AURA_TEST_POSTGRES_SHARE")
DB_PASSWORD = "disposable-fixture-password-6328"
ADMIN_PASSWORD = "disposable-fixture-admin-7163"
DEVICE_KEYS = ["aura-web-" + value * 43 for value in ("q", "r")]


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def process(args):
    with tempfile.TemporaryFile() as logs, subprocess.Popen(args, stdout=logs, stderr=logs) as child:
        try:
            yield child
        except BaseException:
            logs.seek(0)
            if note := logs.read(4096):
                print(note.decode(errors="replace"), file=sys.stderr)
            raise
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=4)


@unittest.skipUnless(PG_BIN and PG_SHARE and sys.platform == "linux" and shutil.which("openssl"),
                     "Needs opt-in native PostgreSQL binaries/share and OpenSSL")
class PostgresTaskAcceptance(unittest.TestCase):
    def test_scoped_tasks_survive_gateway_and_postgres_restart(self):
        import asyncpg
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            data = folder / "pgdata"
            db_port, web_port, other_web_port = port(), port(), port()
            pwfile = folder / "pgadmin.key"
            pwfile.write_text(ADMIN_PASSWORD + "\n")
            pwfile.chmod(0o600)
            subprocess.run(
                [str(Path(PG_BIN) / "initdb"), "-D", str(data), "-L", PG_SHARE, "--username=pgadmin",
                 "--auth=scram-sha-256", "--pwfile=" + str(pwfile), "--no-locale", "--encoding=UTF8"],
                check=True, capture_output=True, timeout=30,
            )
            pwfile.unlink()
            postgres = [
                str(Path(PG_BIN) / "postgres"), "-D", str(data), "-h", "127.0.0.1", "-p", str(db_port),
                "-c", "unix_socket_directories=", "-c", "dynamic_shared_memory_type=mmap", "-c", "shared_buffers=16MB", "-c", "jit=off",
            ]
            sql = re.search(
                r"CREATE SCHEMA aura_device;.*?GRANT SELECT, INSERT, UPDATE, DELETE ON aura_device.tasks_v1 TO aura_device_tasks;",
                (ROOT / "core/deployment/oci/CANDIDATE.tr.md").read_text(), re.DOTALL,
            ).group()

            clip_sql = re.search(
                r"CREATE SCHEMA IF NOT EXISTS aura_device;.*?GRANT SELECT, INSERT, DELETE ON aura_device.saved_clips_v1 TO aura_device_clips;",
                (ROOT / "core/deployment/oci/CANDIDATE.tr.md").read_text(), re.DOTALL,
            ).group()

            async def setup(initial):
                deadline = time.monotonic() + 8
                while True:
                    try:
                        admin = await asyncpg.connect(host="127.0.0.1", port=db_port, user="pgadmin",
                                                      database="postgres", timeout=.5, ssl=False,
                                                      password=ADMIN_PASSWORD)
                        break
                    except (OSError, asyncpg.CannotConnectNowError):
                        # PostgreSQL may already accept TCP while recovering.
                        # Retry only temporary startup/not-yet-listening errors.
                        if time.monotonic() >= deadline:
                            raise
                        await asyncio.sleep(.05)
                try:
                    if initial:
                        await admin.execute(f"CREATE ROLE aura_device_tasks LOGIN PASSWORD '{DB_PASSWORD}'")
                        await admin.execute(sql)
                        await admin.execute(f"CREATE ROLE aura_device_clips LOGIN PASSWORD '{DB_PASSWORD}'")
                        await admin.execute(clip_sql)
                finally:
                    await admin.close()
                if initial:
                    admin = await asyncpg.connect(host="127.0.0.1", port=db_port, user="pgadmin",
                                                  database="postgres", timeout=1, ssl=False,
                                                  password=ADMIN_PASSWORD)
                    try:
                        await admin.execute("CREATE DATABASE aura_restore")
                        await admin.execute("CREATE DATABASE aura_restore_sealed")
                    finally:
                        await admin.close()
                    for database in ("aura_restore", "aura_restore_sealed"):
                        target = await asyncpg.connect(host="127.0.0.1", port=db_port, user="pgadmin",
                                                       database=database, timeout=1, ssl=False,
                                                       password=ADMIN_PASSWORD)
                        try:
                            await target.execute(sql)
                            if database == "aura_restore":
                                await target.execute(clip_sql)
                        finally:
                            await target.close()


            cert, key = folder / "tls.crt", folder / "tls.key"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                 "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                 "-out", str(cert), "-keyout", str(key)], check=True, capture_output=True,
            )
            config, core_key, registry = (folder / name for name in ("postgres.json", "core.key", "devices.json"))
            core_key.write_text("aura-chat-" + "c" * 43)
            config.write_text(json.dumps({"version": 1, "port": db_port, "database": "postgres",
                                          "user": "aura_device_tasks", "password": DB_PASSWORD}))
            target_config = folder / "target-pg.json"
            target_config.write_text(json.dumps({**json.loads(config.read_bytes()), "database": "aura_restore"}))
            sealed_config = folder / "sealed-pg.json"
            sealed_config.write_text(json.dumps({**json.loads(config.read_bytes()), "database": "aura_restore_sealed"}))
            clips_config = folder / "clips-pg.json"
            clips_config.write_text(json.dumps({**json.loads(config.read_bytes()), "user": "aura_device_clips"}))
            restored_clips_config = folder / "restored-clips-pg.json"
            restored_clips_config.write_text(json.dumps({**json.loads(clips_config.read_bytes()), "database": "aura_restore"}))
            for path in (config, target_config, sealed_config, clips_config, restored_clips_config, core_key, key):
                path.chmod(0o600)

            def select(account, keys):
                tmp = folder / "next-registry"
                tmp.write_text(json.dumps({"version": 1, "account": account, "sessions": [
                    {"device": f"d{index}", "digest": hashlib.sha256(token.encode()).hexdigest(),
                     "expires": int(time.time()) + 600} for index, token in enumerate(keys)
                ]}))
                tmp.chmod(0o600)
                tmp.replace(registry)

            select("my-account", DEVICE_KEYS)
            gateway = [sys.executable, "-IB", str(ROOT / "scripts/https_chat/gateway.py"), "serve",
                       "--cert", str(cert), "--tls-key", str(key), "--devices", str(registry),
                       "--core-key-file", str(core_key), "--port", str(web_port),
                       "--tasks-postgres-config", str(config)]
            ctx = ssl.create_default_context(cafile=str(cert))

            def request(token, method, data=None, *, target_port=web_port, category="/chat/tasks/", stream=False):
                with closing(http.client.HTTPSConnection("127.0.0.1", target_port, context=ctx, timeout=6)) as client:
                    headers = {"Authorization": "Bearer " + token,
                               "Origin": f"https://127.0.0.1:{target_port}", "Content-Type": "application/json"}
                    if stream:
                        headers["Accept"] = "application/x-ndjson"
                    client.request("POST", category + method, json.dumps({} if data is None else data), headers)
                    with client.getresponse() as result:
                        payload = result.read()
                        return result.status, ([json.loads(line) for line in payload.splitlines()]
                                               if stream and result.status == 200 else json.loads(payload))

            def await_rows(key, target_port=web_port):
                deadline = time.monotonic() + 8
                while True:
                    try:
                        return request(key, "list", target_port=target_port)
                    except ConnectionRefusedError:
                        if time.monotonic() >= deadline:
                            raise
                        time.sleep(.05)

            first, second = DEVICE_KEYS
            title = "Yarınki AURA kurulumu"
            with process(postgres):
                asyncio.run(setup(True))
                # Real PostgreSQL clip storage over separate TLS and device
                # sessions. Text inference remains a local fixture.
                ready = threading.Event()
                ready.set()
                sent = []
                turn = {"message": "Toplantıya hazırlanıyorum", "answer": "Gündemi birlikte gözden geçirelim."}
                def clips(token, operation, body=None, *, dest=web_port):
                    return request(token, operation, body, target_port=dest, category="/chat/saved/")

                with conversation(ready, observe=sent.append) as core_port:
                    clip_gateway = [*gateway, "--core-port", str(core_port),
                                    "--saved-chat-postgres-config", str(clips_config)]
                    second_clip_gateway = [str(other_web_port) if value == str(web_port) else value
                                           for value in clip_gateway]
                    with process(clip_gateway), process(second_clip_gateway):
                        self.assertEqual(await_rows(first), (200, {"tasks": []}))
                        self.assertEqual(await_rows(second, other_web_port), (200, {"tasks": []}))
                        status, frames = request(first, "reply", {"message": "Yeni oturum"}, category="/chat/", stream=True)
                        self.assertEqual((status, frames[-1]), (200, {"done": True}))
                        self.assertEqual(clips(second, "list", dest=other_web_port), (200, {"snippets": []}))
                        self.assertEqual(clips(first, "save", turn), (200, {"ok": True}))
                        status, records = clips(second, "list", dest=other_web_port)
                        self.assertEqual(status, 200)
                        self.assertEqual(len(records["snippets"]), 1)
                        clip = records["snippets"][0]
                        self.assertEqual(clip, {"id": clip["id"], **turn})
                        selected = {"message": "Bu görüşmeyi özetle", "saved_clip_id": clip["id"]}
                        response = request(second, "reply", selected, target_port=other_web_port, category="/chat/", stream=True)
                        self.assertEqual((response[0], response[1][-1]), (200, {"done": True}))
                        self.assertEqual(json.loads(sent[-1][-2]["content"]), {"alıntı": turn})
                        self.assertEqual(sent[-1][-1]["content"], selected["message"])
                        extra = {"message": "İkinci görüşme", "answer": "Maddeyi bitirdik."}
                        self.assertEqual(clips(first, "save", extra), (200, {"ok": True}))
                        extra_id = next(item["id"] for item in clips(second, "list", dest=other_web_port)[1]["snippets"]
                                        if item["message"] == extra["message"])
                        batch = {"message": "İkisini özetle", "saved_clip_ids": [extra_id, clip["id"]]}
                        response = request(second, "reply", batch, target_port=other_web_port, category="/chat/", stream=True)
                        self.assertEqual((response[0], response[1][-1]), (200, {"done": True}))
                        self.assertEqual(json.loads(sent[-1][-2]["content"]), {"alıntılar": [extra, turn]})
                        updated = {**extra, "answer": "Güncel kayıt."}
                        self.assertEqual(clips(first, "replace", {"id": extra_id, **updated}), (200, {"ok": True}))
                        made = clips(second, "list", dest=other_web_port)[1]["snippets"]
                        self.assertEqual(len(made), 2)
                        self.assertNotEqual(made[1]["id"], extra_id)
                        self.assertEqual(made[0], clip)
                        self.assertEqual(made[1], {"id": made[1]["id"], **updated})
                        self.assertEqual(clips(second, "replace", {"id": extra_id, **extra}, dest=other_web_port)[0], 409)
                        self.assertEqual(clips(first, "list"), (200, {"snippets": made}))
                        self.assertEqual(clips(first, "delete", {"id": made[1]["id"]}), (200, {"ok": True}))
                        count = len(sent)
                        self.assertEqual(request(second, "reply", batch, target_port=other_web_port,
                                                 category="/chat/", stream=True)[0], 404)
                        self.assertEqual(len(sent), count)
                        request(second, "reply", {"message": "Alıntısız soru"}, target_port=other_web_port,
                                category="/chat/", stream=True)
                        self.assertEqual(len(sent[-1]), 2)
                        self.assertEqual(len(clips(first, "list")[1]["snippets"]), 1)
                        self.assertEqual(clips(first, "save", {"message": "A\x00", "answer": "B"})[0], 422)
                        overflow_ids = [f"{i:032x}" for i in range(1, 15)]

                        async def change_overflow(add):
                            pg = await asyncpg.connect(host="127.0.0.1", port=db_port, user="aura_device_clips",
                                                       database="postgres", timeout=1, ssl=False, password=DB_PASSWORD)
                            try:
                                if add:
                                    await pg.executemany(
                                        "INSERT INTO aura_device.saved_clips_v1 (account, id, message, answer) "
                                        "VALUES ($1, $2, $3, $4)",
                                        [("my-account", ident, chr(92) * 4000, chr(92) * 12000)
                                         for ident in overflow_ids],
                                    )
                                else:
                                    await pg.execute(
                                        "DELETE FROM aura_device.saved_clips_v1 WHERE account = $1 AND id = ANY($2::text[])",
                                        "my-account", overflow_ids,
                                    )
                            finally:
                                await pg.close()

                        asyncio.run(change_overflow(True))
                        count_before = len(sent)
                        self.assertEqual(clips(first, "list")[0], 503)
                        self.assertEqual(request(second, "reply", selected, target_port=other_web_port,
                                                 category="/chat/", stream=True)[0], 503)
                        self.assertEqual(len(sent), count_before)
                        asyncio.run(change_overflow(False))

                        prompts = len(sent)
                        select("other-account", [second])
                        self.assertEqual(clips(second, "list", dest=other_web_port), (200, {"snippets": []}))
                        self.assertEqual(clips(second, "delete", {"id": clip["id"]}, dest=other_web_port)[0], 404)
                        self.assertEqual(request(second, "reply", selected, target_port=other_web_port,
                                                 category="/chat/", stream=True)[0], 404)
                        select("my-account", [first])
                        self.assertEqual(clips(second, "list", dest=other_web_port)[0], 401)
                        self.assertEqual(request(second, "reply", selected, target_port=other_web_port,
                                                 category="/chat/", stream=True)[0], 401)
                        self.assertEqual(len(sent), prompts)
                        select("my-account", DEVICE_KEYS)

                    with process(clip_gateway):
                        await_rows(first)
                        self.assertEqual(clips(first, "list"), (200, {"snippets": [clip]}))
                        clip_backup_dir, clip_key_dir = folder / "sealed-clips", folder / "clip-keys"
                        clip_backup_dir.mkdir(mode=0o700)
                        clip_key_dir.mkdir(mode=0o700)
                        master, wrong = clip_key_dir / "backup.key", clip_key_dir / "wrong.key"
                        for entry in (master, wrong):
                            entry.write_bytes(os.urandom(32))
                            entry.chmod(0o600)
                        archive = clip_backup_dir / "clips.auraenc"
                        state_tool = [sys.executable, "-IB", str(ROOT / "core/deployment/oci/oci_a1_device_state.py")]
                        backup = [*state_tool, "backup-postgres-clips", "--config", str(clips_config),
                                  "--account", "my-account", "--target", str(archive)]
                        self.assertEqual(subprocess.run(backup, capture_output=True, timeout=8).returncode, 2)
                        report = subprocess.run([*backup, "--encryption-key-file", str(master)],
                                                capture_output=True, timeout=8)
                        self.assertEqual(report.returncode, 0, report.stderr)
                        receipt = json.loads(report.stdout)
                        self.assertEqual((receipt["cipher"], receipt["records"]), ("AES-256-GCM", 1))
                        frozen = archive.read_bytes()
                        self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
                        for secret in (turn["message"].encode(), turn["answer"].encode(), DB_PASSWORD.encode(),
                                       master.read_bytes(), b"my-account"):
                            self.assertNotIn(secret, frozen)
                        restore = [*state_tool, "restore-postgres-clips", "--config", str(restored_clips_config)]
                        clip_domain = b"aura-postgres-device-clips-aes-gcm-v1\0"
                        bad = clip_backup_dir / "tampered.auraenc"
                        bad_data = frozen[:-1] + bytes([frozen[-1] ^ 1])
                        bad.write_bytes(bad_data)
                        bad.chmod(0o600)
                        bad_digest = "sha256:" + hashlib.sha256(clip_domain + bad_data).hexdigest()
                        for account, artifact, fingerprint, key_file in (
                            ("other-account", archive, receipt["fingerprint"], master),
                            ("my-account", archive, receipt["fingerprint"], wrong),
                            ("my-account", bad, bad_digest, master),
                        ):
                            reject = subprocess.run([*restore, "--account", account, "--source", str(artifact),
                                                     "--expected-fingerprint", fingerprint, "--encryption-key-file",
                                                     str(key_file)], capture_output=True, timeout=8)
                            self.assertEqual(reject.returncode, 2)
                        legacy_magic = b"AURA-PG-TASKS-AES256GCM-V1\0"
                        wrong_purpose = clip_backup_dir / "wrong-purpose.auraenc"
                        relabelled = legacy_magic + frozen[len(legacy_magic):]
                        wrong_purpose.write_bytes(relabelled)
                        wrong_purpose.chmod(0o600)
                        task_digest = "sha256:" + hashlib.sha256(
                            b"aura-postgres-device-tasks-aes-gcm-v1\0" + relabelled
                        ).hexdigest()
                        self.assertEqual(subprocess.run(
                            [*state_tool, "restore-postgres", "--config", str(target_config), "--account", "my-account",
                             "--source", str(wrong_purpose), "--expected-fingerprint", task_digest,
                             "--encryption-key-file", str(master)], capture_output=True, timeout=8).returncode, 2)
                        correct = [*restore, "--account", "my-account", "--source", str(archive),
                                   "--expected-fingerprint", receipt["fingerprint"], "--encryption-key-file", str(master)]
                        verdict = subprocess.run(correct, capture_output=True, timeout=8)
                        self.assertEqual(verdict.returncode, 0, verdict.stderr)
                        self.assertEqual(json.loads(verdict.stdout)["fingerprint"], receipt["fingerprint"])
                        self.assertEqual(subprocess.run(correct, capture_output=True, timeout=8).returncode, 2)
                        recovery_gateway = [str(restored_clips_config) if value == str(clips_config) else value
                                            for value in second_clip_gateway]
                        with process(recovery_gateway):
                            await_rows(second, other_web_port)
                            for token in DEVICE_KEYS:
                                self.assertEqual(clips(token, "list", dest=other_web_port), (200, {"snippets": [clip]}))
                            request(second, "reply", {"message": "Geri yüklemeden sonra normal soru"},
                                    target_port=other_web_port, category="/chat/", stream=True)
                            self.assertEqual(len(sent[-1]), 2, "recovery must not inject context")
                            response = request(second, "reply", selected, target_port=other_web_port,
                                               category="/chat/", stream=True)
                            self.assertEqual((response[0], response[1][-1]), (200, {"done": True}))
                            self.assertEqual(json.loads(sent[-1][-2]["content"]), {"alıntı": turn})
                        self.assertEqual(clips(second, "delete", {"id": clip["id"]}), (200, {"ok": True}))
                        self.assertEqual(clips(first, "list"), (200, {"snippets": []}))

                # Simulate the registry changing after SQL was sent but
                # before COMMIT. The real database must retain no row.
                sys.path.insert(0, str(ROOT / "scripts" / "https_chat"))
                try:
                    from gateway import PostgresTasks
                finally:
                    sys.path.pop(0)
                store = PostgresTasks(config)
                observed = iter((True, True, False))
                self.assertEqual(asyncio.run(store.apply("my-account", "create", {"title": "Geri alınacak"},
                                                         lambda: next(observed))), (401, None))
                with process(gateway):
                    self.assertEqual(await_rows(first), (200, {"tasks": []}))
                    status, payload = request(first, "create", {"title": title})
                    self.assertEqual(status, 200)
                    task = payload["tasks"][0]
                    self.assertEqual(await_rows(second), (200, {"tasks": [task]}))
                    select("other-account", [second])
                    self.assertEqual(await_rows(second), (200, {"tasks": []}))
                    self.assertEqual(request(second, "delete", {"id": task["id"]})[0], 404)
                    self.assertEqual(await_rows(first)[0], 401)
                    self.assertEqual(request(second, "create", {"title": "Başka hesap görevi"})[0], 200)

                select("my-account", DEVICE_KEYS)
                cli = [sys.executable, "-IB", str(ROOT / "core/deployment/oci/oci_a1_device_state.py")]
                # The earlier clip test deliberately deleted the original; save a new
                # clip via the real HTTPS entry before taking the combined snapshot.
                with process(clip_gateway):
                    await_rows(first)
                    self.assertEqual(clips(first, "save", turn), (200, {"ok": True}))

                combined_config = folder / "combined-pg.json"
                combined_target = folder / "combined-target.json"
                for path, db in ((combined_config, "postgres"), (combined_target, "aura_restore_combined")):
                    path.write_text(json.dumps({**json.loads(config.read_bytes()),
                                                "database": db, "user": "aura_device_recovery"}))
                    path.chmod(0o600)

                combined_read = folder / "combined-read-pg.json"
                combined_read.write_text(json.dumps({**json.loads(combined_target.read_bytes()),
                                                     "user": "aura_device_recovery_read"}))
                combined_read.chmod(0o600)

                async def recovery_fixture():
                    async def connect(database):
                        return await asyncpg.connect(host="127.0.0.1", port=db_port, user="pgadmin",
                                                     database=database, timeout=1, ssl=False, password=ADMIN_PASSWORD)
                    admin = await connect("postgres")
                    try:
                        await admin.execute(f"CREATE ROLE aura_device_recovery LOGIN PASSWORD '{DB_PASSWORD}'")
                        await admin.execute(f"CREATE ROLE aura_device_recovery_read LOGIN PASSWORD '{DB_PASSWORD}'")
                        await admin.execute("CREATE DATABASE aura_restore_combined")
                        await admin.execute("GRANT USAGE ON SCHEMA aura_device TO aura_device_recovery")
                        await admin.execute("GRANT SELECT ON aura_device.tasks_v1, aura_device.saved_clips_v1 TO aura_device_recovery")
                    finally:
                        await admin.close()
                    target = await connect("aura_restore_combined")
                    await target.execute(sql)
                    await target.execute(clip_sql)
                    await target.execute("GRANT USAGE ON SCHEMA aura_device TO aura_device_recovery")
                    await target.execute("GRANT SELECT, INSERT ON aura_device.tasks_v1 TO aura_device_recovery")
                    await target.execute("GRANT SELECT ON aura_device.saved_clips_v1 TO aura_device_recovery")
                    await target.execute("GRANT USAGE ON SCHEMA aura_device TO aura_device_recovery_read")
                    await target.execute(
                        "GRANT SELECT ON aura_device.tasks_v1, aura_device.saved_clips_v1 TO aura_device_recovery_read"
                    )
                    return target

                async def combined_roundtrip():
                    admin = await recovery_fixture()
                    try:
                        both = clip_backup_dir / "device.auraenc"
                        save_both = [*cli, "backup-postgres-device", "--config", str(combined_config),
                                     "--target", str(both), "--account", "my-account", "--encryption-key-file", str(master)]
                        # Subprocesses use the installed operator entry point, not DB helper calls.
                        report = subprocess.run(save_both, capture_output=True, timeout=8)
                        self.assertEqual(report.returncode, 0, report.stderr)
                        receipt_both = json.loads(report.stdout)
                        self.assertEqual(receipt_both["groups"], {"tasks": 1, "clips": 1})
                        self.assertEqual(both.stat().st_mode & 0o777, 0o600)
                        for private in (title.encode(), turn["message"].encode(), DB_PASSWORD.encode(), b"my-account"):
                            self.assertNotIn(private, both.read_bytes())
                        offline_check = [*cli, "verify-postgres-device", "--source", str(both),
                                         "--expected-fingerprint", receipt_both["fingerprint"]]

                        def verify_with(account, key_file, command=offline_check):
                            return subprocess.run([*command, "--account", account,
                                                   "--encryption-key-file", str(key_file)],
                                                  capture_output=True, timeout=8)

                        verified = verify_with("my-account", master)
                        self.assertEqual(verified.returncode, 0, verified.stderr)
                        self.assertEqual(json.loads(verified.stdout), {
                            **receipt_both, "status": "backup_verified_offline",
                        })
                        for private in (title.encode(), turn["message"].encode(), DB_PASSWORD.encode(), b"my-account"):
                            self.assertNotIn(private, verified.stdout + verified.stderr)
                        self.assertEqual(verify_with("my-account", wrong).returncode, 2)
                        self.assertEqual(verify_with("other-account", master).returncode, 2)
                        changed = both.with_name("changed-device.auraenc")
                        original = both.read_bytes()
                        changed.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
                        changed.chmod(0o600)
                        tampered = [str(changed) if value == str(both) else value for value in offline_check]
                        self.assertEqual(verify_with("my-account", master, tampered).returncode, 2)
                        target_check = [*cli, "check-postgres-device", "--config", str(combined_read),
                                        "--source", str(both), "--expected-fingerprint",
                                        receipt_both["fingerprint"]]
                        empty_target = verify_with("my-account", master, target_check)
                        self.assertEqual(empty_target.returncode, 3, empty_target.stderr)
                        self.assertEqual(empty_target.stdout, b"")
                        self.assertEqual(verify_with("other-account", master, target_check).returncode, 2)
                        self.assertEqual(await admin.fetchval("SELECT count(*) FROM aura_device.tasks_v1"), 0)
                        self.assertEqual(await admin.fetchval("SELECT count(*) FROM aura_device.saved_clips_v1"), 0)
                        load_both = [*cli, "restore-postgres-device", "--config", str(combined_target),
                                     "--source", str(both), "--account", "my-account", "--expected-fingerprint",
                                     receipt_both["fingerprint"]]
                        def restore_with(key_file):
                            return subprocess.run([*load_both, "--encryption-key-file", str(key_file)],
                                                  capture_output=True, timeout=8)
                        self.assertEqual(restore_with(wrong).returncode, 2)
                        # SQL can insert tasks but not clips: the first insertion must also roll back.
                        self.assertEqual(restore_with(master).returncode, 2)
                        self.assertEqual(await admin.fetchval("SELECT count(*) FROM aura_device.tasks_v1"), 0)
                        self.assertEqual(await admin.fetchval("SELECT count(*) FROM aura_device.saved_clips_v1"), 0)
                        await admin.execute("GRANT INSERT ON aura_device.saved_clips_v1 TO aura_device_recovery")
                        rotated = both.with_name("device-new-key.auraenc")
                        rotate = [*cli, "rotate-postgres-device-key", "--source", str(both),
                                  "--target", str(rotated), "--expected-fingerprint", receipt_both["fingerprint"],
                                  "--new-encryption-key-file", str(wrong)]
                        self.assertEqual(verify_with("other-account", master, rotate).returncode, 2)
                        self.assertFalse(rotated.exists())
                        self.assertEqual(verify_with("my-account", wrong, rotate).returncode, 2)
                        self.assertFalse(rotated.exists())
                        rekeyed = verify_with("my-account", master, rotate)
                        self.assertEqual(rekeyed.returncode, 0, rekeyed.stderr)
                        new_receipt = json.loads(rekeyed.stdout)
                        self.assertEqual(new_receipt["status"], "backup_key_rotated_offline")
                        self.assertEqual(new_receipt["groups"], receipt_both["groups"])
                        self.assertNotEqual(new_receipt["fingerprint"], receipt_both["fingerprint"])
                        self.assertEqual(both.read_bytes(), original)
                        self.assertEqual(rotated.stat().st_mode & 0o777, 0o600)
                        rotated_bytes = rotated.read_bytes()
                        self.assertEqual(verify_with("my-account", master, rotate).returncode, 2)
                        self.assertEqual(rotated.read_bytes(), rotated_bytes)
                        for private in (title.encode(), turn["message"].encode(), b"my-account"):
                            self.assertNotIn(private, rotated_bytes + rekeyed.stdout + rekeyed.stderr)
                        load_rotated = [str(rotated) if value == str(both) else new_receipt["fingerprint"]
                                        if value == receipt_both["fingerprint"] else value for value in load_both]
                        self.assertEqual(subprocess.run([*load_rotated, "--encryption-key-file", str(master)],
                                                        capture_output=True, timeout=8).returncode, 2)
                        restored_both = subprocess.run([*load_rotated, "--encryption-key-file", str(wrong)],
                                                       capture_output=True, timeout=8)
                        self.assertEqual(restored_both.returncode, 0, restored_both.stderr)
                        self.assertEqual(json.loads(restored_both.stdout)["groups"], receipt_both["groups"])
                        self.assertEqual(await admin.fetchval("SELECT title FROM aura_device.tasks_v1"), title)
                        self.assertEqual(await admin.fetchval("SELECT message FROM aura_device.saved_clips_v1"), turn["message"])
                        self.assertEqual(restore_with(master).returncode, 2)
                        for table in ("tasks_v1", "saved_clips_v1"):
                            self.assertFalse(await admin.fetchval(
                                "SELECT has_table_privilege('aura_device_recovery_read', $1::text, 'INSERT')",
                                f"aura_device.{table}",
                            ))
                        # An unrelated account never participates in the match.
                        await admin.execute(
                            "INSERT INTO aura_device.tasks_v1 (account, id, title, completed, created_at) "
                            "VALUES ('other-account', $1, 'Başka cihazın görevi', false, NOW())", "a" * 32,
                        )
                        matched = verify_with("my-account", master, target_check)
                        self.assertEqual(matched.returncode, 0, matched.stderr)
                        self.assertEqual(json.loads(matched.stdout), {**receipt_both, "status": "target_matches_backup"})
                        for private in (title.encode(), turn["message"].encode(), DB_PASSWORD.encode(),
                                        b"my-account", b"other-account"):
                            self.assertNotIn(private, matched.stdout + matched.stderr)
                        await admin.execute(
                            "UPDATE aura_device.saved_clips_v1 SET answer='Aynı sayıda ama değişmiş yanıt' "
                            "WHERE account='my-account'"
                        )
                        drift = verify_with("my-account", master, target_check)
                        self.assertEqual(drift.returncode, 3, drift.stderr)
                        self.assertEqual(drift.stdout, b"")
                        self.assertNotIn("Aynı sayıda".encode(), drift.stderr)
                        self.assertEqual(await admin.fetchval(
                            "SELECT answer FROM aura_device.saved_clips_v1 WHERE account='my-account'"
                        ), "Aynı sayıda ama değişmiş yanıt")
                    finally:
                        await admin.close()

                asyncio.run(combined_roundtrip())

                # Migrate real file-backed records to the empty account in
                # native PostgreSQL, then read via the two device sessions.
                select("migration-account", DEVICE_KEYS)
                file_tasks, file_clips = folder / "legacy-tasks", folder / "legacy-clips"
                for directory in (file_tasks, file_clips):
                    directory.mkdir(mode=0o700)
                endpoints = gateway[:-2]
                with process([*endpoints, "--tasks-dir", str(file_tasks), "--saved-chat-dir", str(file_clips)]):
                    self.assertEqual(await_rows(first), (200, {"tasks": []}))
                    self.assertEqual(request(first, "create", {"title": "İlk görev"})[0], 200)
                    self.assertEqual(request(first, "create", {"title": "İkinci görev"})[0], 200)
                    old_tasks = await_rows(first)[1]["tasks"]
                    self.assertEqual(request(first, "complete", {"id": old_tasks[0]["id"]})[0], 200)
                    old_tasks = await_rows(first)
                    for text in ("Önce bunu hatırla", "Sonra bunu hatırla"):
                        self.assertEqual(request(first, "save", {"message": text, "answer": "Kaydettim."},
                                                 category="/chat/saved/")[0], 200)
                    old_clips = request(second, "list", category="/chat/saved/")
                old_bytes = {path: path.read_bytes() for directory in (file_tasks, file_clips)
                             for path in directory.iterdir()}
                migration = clip_backup_dir / "migration.auraenc"
                scope = ["--account", "migration-account", "--encryption-key-file", str(master)]
                cmd = [*cli, "export-file-device-for-postgres", *scope, "--tasks-dir", str(file_tasks),
                       "--saved-chat-dir", str(file_clips), "--target", str(migration)]
                exported = subprocess.run(cmd, capture_output=True, timeout=8)
                self.assertEqual(exported.returncode, 0, exported.stderr)
                receipt_migration = json.loads(exported.stdout)
                self.assertEqual(receipt_migration["groups"], {"tasks": 2, "clips": 2})
                self.assertNotIn("İlk görev".encode(), migration.read_bytes())
                self.assertEqual({path: path.read_bytes() for path in old_bytes}, old_bytes)
                archive_inputs = ["--source", str(migration), "--expected-fingerprint", receipt_migration["fingerprint"]]
                verification = subprocess.run([*cli, "verify-postgres-device", *scope, *archive_inputs],
                                              capture_output=True, timeout=8)
                self.assertEqual(verification.returncode, 0, verification.stderr)
                migration_restore = [*cli, "restore-postgres-device", "--config", str(combined_target),
                                     *scope, *archive_inputs]
                imported = subprocess.run(migration_restore, capture_output=True, timeout=8)
                self.assertEqual(imported.returncode, 0, imported.stderr)
                self.assertEqual(subprocess.run(migration_restore, capture_output=True, timeout=8).returncode, 2)
                pg_moved = [*endpoints, "--tasks-postgres-config", str(combined_target.with_name("migrated-tasks.json")),
                            "--saved-chat-postgres-config", str(combined_target.with_name("migrated-clips.json"))]
                for path, role in [(combined_target.with_name("migrated-tasks.json"), "aura_device_tasks"),
                                   (combined_target.with_name("migrated-clips.json"), "aura_device_clips")]:
                    path.write_text(json.dumps({**json.loads(combined_target.read_bytes()), "user": role}))
                    path.chmod(0o600)
                pg_second = [str(other_web_port) if value == str(web_port) else value for value in pg_moved]
                with process(pg_moved), process(pg_second):
                    self.assertEqual(await_rows(first), old_tasks)
                    self.assertEqual(await_rows(second, other_web_port), old_tasks)
                    self.assertEqual(request(second, "list", category="/chat/saved/", target_port=other_web_port),
                                     old_clips)
                    self.assertEqual(request(first, "list", category="/chat/saved/"), old_clips)
                select("my-account", DEVICE_KEYS)
                snapshot = folder / "snapshot.json"
                export = [*cli, "backup-postgres", "--config", str(config), "--account", "my-account",
                          "--target", str(snapshot)]
                outcome = subprocess.run(export, capture_output=True, timeout=8)
                self.assertEqual(outcome.returncode, 0, outcome.stderr)
                receipt = json.loads(outcome.stdout)
                self.assertEqual(receipt["records"], 1)
                raw = snapshot.read_bytes()
                self.assertEqual(snapshot.stat().st_mode & 0o777, 0o600)
                self.assertNotIn(DB_PASSWORD.encode(), raw)
                self.assertNotIn("Başka hesap".encode(), raw)
                self.assertEqual(subprocess.run(export, capture_output=True, timeout=8).returncode, 2)
                self.assertEqual(snapshot.read_bytes(), raw)

                load = [*cli, "restore-postgres", "--config", str(target_config), "--source", str(snapshot)]
                for account, fingerprint in (("other-account", receipt["fingerprint"]), ("my-account", "sha256:" + "0" * 64)):
                    rejected = subprocess.run([*load, "--account", account, "--expected-fingerprint", fingerprint],
                                              capture_output=True, timeout=8)
                    self.assertEqual(rejected.returncode, 2)
                restore = [*load, "--account", "my-account", "--expected-fingerprint", receipt["fingerprint"]]
                loaded = subprocess.run(restore, capture_output=True, timeout=8)
                self.assertEqual(loaded.returncode, 0, loaded.stderr)
                self.assertEqual(json.loads(loaded.stdout)["fingerprint"], receipt["fingerprint"])
                self.assertEqual(subprocess.run(restore, capture_output=True, timeout=8).returncode, 2)
                target_copy = folder / "target-copy.json"
                re_export = [*cli, "backup-postgres", "--config", str(target_config), "--account", "my-account",
                             "--target", str(target_copy)]
                result = subprocess.run(re_export, capture_output=True, timeout=8)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(target_copy.read_bytes(), raw)

                moved = [str(target_config) if value == str(config) else value for value in gateway]
                independent = [str(other_web_port) if value == str(web_port) else value for value in moved]
                with process(moved), process(independent):
                    self.assertEqual(await_rows(first), (200, {"tasks": [task]}))
                    self.assertEqual(await_rows(second, other_web_port), (200, {"tasks": [task]}))
                # Exercise a separate empty database without ever writing the
                # decrypted artifact alongside the sealed backup.
                sealed_dir, key_dir = folder / "sealed", folder / "keys"
                sealed_dir.mkdir(mode=0o700)
                key_dir.mkdir(mode=0o700)
                encryption_key, wrong_key = key_dir / "backup.key", key_dir / "wrong.key"
                for helper in (encryption_key, wrong_key):
                    helper.write_bytes(os.urandom(32))
                    helper.chmod(0o600)
                sealed = sealed_dir / "tasks.auraenc"
                sealed_flags = ["--encryption-key-file", str(encryption_key)]
                save_sealed = [*cli, "backup-postgres", "--config", str(config), "--account", "my-account",
                               *sealed_flags, "--target"]
                result = subprocess.run([*save_sealed, str(sealed)], capture_output=True, timeout=8)
                self.assertEqual(result.returncode, 0, result.stderr)
                sealed_receipt = json.loads(result.stdout)
                self.assertEqual(sealed_receipt["cipher"], "AES-256-GCM")
                envelope = sealed.read_bytes()
                self.assertEqual(sealed.stat().st_mode & 0o777, 0o600)
                self.assertNotIn(title.encode(), envelope)
                self.assertNotIn(b"my-account", envelope)
                self.assertNotIn(DB_PASSWORD.encode(), envelope)
                self.assertNotIn(encryption_key.read_bytes(), envelope)
                # Repeated exports get independent nonces and never replace.
                again = sealed_dir / "another.auraenc"
                self.assertEqual(subprocess.run([*save_sealed, str(sealed)], capture_output=True, timeout=8).returncode, 2)
                self.assertEqual(subprocess.run([*save_sealed, str(again)], capture_output=True, timeout=8).returncode, 0)
                self.assertNotEqual(again.read_bytes(), envelope)
                locked_base = [*cli, "restore-postgres", "--config", str(sealed_config), "--account", "my-account"]
                fail_no_key = [*locked_base, "--source", str(sealed), "--expected-fingerprint",
                               sealed_receipt["fingerprint"]]
                self.assertEqual(subprocess.run(fail_no_key, capture_output=True, timeout=8).returncode, 2)
                self.assertEqual(subprocess.run([*fail_no_key, "--encryption-key-file", str(wrong_key)],
                                                capture_output=True, timeout=8).returncode, 2)
                tampered = sealed_dir / "tampered.auraenc"
                bad = envelope[:-1] + bytes([envelope[-1] ^ 1])
                tampered.write_bytes(bad)
                tampered.chmod(0o600)
                # Even refreshing the separately saved digest does not bypass
                # ciphertext authentication. The correct restore following
                # these denials proves the target account was still empty.
                tampered_digest = "sha256:" + hashlib.sha256(
                    b"aura-postgres-device-tasks-aes-gcm-v1\0" + bad
                ).hexdigest()
                self.assertEqual(subprocess.run([*locked_base, *sealed_flags, "--source", str(tampered),
                                                "--expected-fingerprint", tampered_digest],
                                                capture_output=True, timeout=8).returncode, 2)
                wrong_account = [value if value != "my-account" else "other-account" for value in fail_no_key]
                self.assertEqual(subprocess.run([*wrong_account, *sealed_flags], capture_output=True,
                                                timeout=8).returncode, 2)
                correct = subprocess.run([*fail_no_key, *sealed_flags], capture_output=True, timeout=8)
                self.assertEqual(correct.returncode, 0, correct.stderr)
                self.assertEqual(json.loads(correct.stdout)["fingerprint"], sealed_receipt["fingerprint"])
                self.assertEqual(subprocess.run([*fail_no_key, *sealed_flags], capture_output=True, timeout=8).returncode, 2)
                sealed_gateway = [str(sealed_config) if value == str(config) else value for value in gateway]
                with process(sealed_gateway):
                    self.assertEqual(await_rows(first), (200, {"tasks": [task]}))
                    self.assertEqual(await_rows(second), (200, {"tasks": [task]}))
                self.assertEqual({entry.suffix for entry in sealed_dir.iterdir()}, {".auraenc"})
            select("my-account", DEVICE_KEYS)
            with process(postgres):
                asyncio.run(setup(False))
                with process(gateway):
                    self.assertEqual(await_rows(second), (200, {"tasks": [task]}))
                    status, payload = request(second, "complete", {"id": task["id"]})
                    self.assertEqual(status, 200)
                    self.assertEqual(payload["tasks"], [{**task, "completed": True}])
                    rename = {"id": task["id"], "previous_title": task["title"], "title": "Yenilenen başlık"}
                    self.assertEqual(request(first, "rename", rename),
                                     (200, {"tasks": [{**task, "title": rename["title"], "completed": True}]}))
                    self.assertEqual(request(second, "rename", {**rename, "title": "Eski başlık"})[0], 409)
                    task = {**task, "title": rename["title"]}
                    self.assertEqual(request(first, "reopen", {"id": task["id"]}), (200, {"tasks": [task]}))
                    self.assertEqual(request(first, "reopen", {"id": task["id"]}), (200, {"tasks": [task]}))
                    self.assertEqual(request(second, "list"), (200, {"tasks": [task]}))
                    batch = {"titles": ["İlk adım", "İkinci adım", "Üçüncü adım"]}
                    status, body = request(first, "create-list", batch)
                    self.assertEqual(status, 200)
                    created = body["tasks"]
                    self.assertEqual([row["title"] for row in created], [task["title"], *batch["titles"]])
                    self.assertEqual(request(second, "create-list", {"titles": ["Yazılmayacak", "İkinci adım"]})[0], 409)
                    self.assertEqual(request(second, "create-list", {"titles": ["Yazılmayacak", first]})[0], 422)
                    self.assertEqual(request(second, "list"), (200, {"tasks": created}))
                    review = [{key: row[key] for key in ("id", "title")} for row in created[1:]]
                    finish = {"reviews": review, "completed": True}
                    invalid = {**finish, "reviews": [review[0], {**review[1], "title": "Eski başlık"}]}
                    self.assertEqual(request(second, "set-list-status", invalid)[0], 409)
                    self.assertEqual(request(first, "list"), (200, {"tasks": created}))
                    expected = [created[0], *({**row, "completed": True} for row in created[1:])]
                    self.assertEqual(request(second, "set-list-status", finish), (200, {"tasks": expected}))
                    self.assertEqual(request(first, "list"), (200, {"tasks": expected}))
                    self.assertEqual(request(first, "set-list-status", finish)[0], 409)
                    self.assertEqual(request(first, "set-list-status", {**finish, "completed": False}),
                                     (200, {"tasks": created}))
                    for row in created[1:]:
                        self.assertEqual(request(first, "delete", {"id": row["id"]})[0], 200)
                    self.assertEqual(request(first, "delete", {"id": task["id"]}), (200, {"tasks": []}))
