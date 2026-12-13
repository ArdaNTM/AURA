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
import time
import unittest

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
            for path in (config, target_config, sealed_config, core_key, key):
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

            def request(token, method, data=None, *, target_port=web_port):
                with closing(http.client.HTTPSConnection("127.0.0.1", target_port, context=ctx, timeout=6)) as client:
                    client.request("POST", "/chat/tasks/" + method, json.dumps({} if data is None else data),
                                   {"Authorization": "Bearer " + token,
                                    "Origin": f"https://127.0.0.1:{target_port}", "Content-Type": "application/json"})
                    with client.getresponse() as result:
                        return result.status, json.loads(result.read())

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
                    self.assertEqual(request(first, "delete", {"id": task["id"]}), (200, {"tasks": []}))
