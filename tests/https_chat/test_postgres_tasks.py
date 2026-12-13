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
            db_port, web_port = port(), port()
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
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise
                        await asyncio.sleep(.05)
                try:
                    if initial:
                        await admin.execute(f"CREATE ROLE aura_device_tasks LOGIN PASSWORD '{DB_PASSWORD}'")
                        await admin.execute(sql)
                finally:
                    await admin.close()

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
            for path in (config, core_key, key):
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

            def request(token, method, data=None):
                with closing(http.client.HTTPSConnection("127.0.0.1", web_port, context=ctx, timeout=6)) as client:
                    client.request("POST", "/chat/tasks/" + method, json.dumps({} if data is None else data),
                                   {"Authorization": "Bearer " + token,
                                    "Origin": f"https://127.0.0.1:{web_port}", "Content-Type": "application/json"})
                    with client.getresponse() as result:
                        return result.status, json.loads(result.read())

            def await_rows(key):
                deadline = time.monotonic() + 8
                while True:
                    try:
                        return request(key, "list")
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
            select("my-account", DEVICE_KEYS)
            with process(postgres):
                asyncio.run(setup(False))
                with process(gateway):
                    self.assertEqual(await_rows(second), (200, {"tasks": [task]}))
                    status, payload = request(second, "complete", {"id": task["id"]})
                    self.assertEqual(status, 200)
                    self.assertEqual(payload["tasks"], [{**task, "completed": True}])
                    self.assertEqual(request(first, "delete", {"id": task["id"]}), (200, {"tasks": []}))
