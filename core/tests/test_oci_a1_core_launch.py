"""OCI profile validation and true Core launch against a local Ollama fixture."""
from __future__ import annotations

import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import pytest

DEPLOY = Path(__file__).resolve().parents[1] / "deployment" / "oci"
SPEC = importlib.util.spec_from_file_location("oci_core_probe", DEPLOY / "oci_core_probe.py")
assert SPEC is not None and SPEC.loader is not None
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)
TOKEN = "fixture-only-not-a-real-account-token"
MODEL = "fixture-aura:1"
MESSAGE = "Bugünkü deneme hazır mı?"
REPLY = "Merhaba, AURA deneme yanıtı hazır."

def config() -> dict[str, str]:
    return {
        "AURA_STORAGE_MODE": "local",
        "AURA_RUNTIME": "ollama",
        "AURA_MODEL": MODEL,
        "AURA_API_BEARER_TOKEN": TOKEN,
        "AURA_BACKEND_ENDPOINT": "http://127.0.0.1:11434",
        "AURA_OLLAMA_BASE_URL": "http://127.0.0.1:11434",
    }

def test_accepts_linux_a1():
    assert not PROBE.configuration_errors(config(), "Linux", "aarch64")

@pytest.mark.parametrize(("key", "value"), [
    ("AURA_CORE_HOST", "0.0.0.0"),
    ("AURA_CORE_PORT", "65536"),
    ("AURA_STORAGE_MODE", "remote"),
    ("AURA_RUNTIME", "mock"),
    ("AURA_MODEL", ""),
    ("AURA_API_BEARER_TOKEN", "short-secret"),
    ("AURA_API_BEARER_TOKEN", "a" * 32 + " b"),
    ("AURA_BACKEND_ENDPOINT", "http://user:password@localhost"),
    ("AURA_BACKEND_ENDPOINT", "http://localhost:65536"),
    ("AURA_BACKEND_ENDPOINT", "http://localhost/?secret=private"),
    ("AURA_OLLAMA_BASE_URL", "http://127.0.0.1:9444"),
])
def test_bad_config_does_not_echo_secrets(key, value):
    env = config()
    env[key] = value
    messages = PROBE.configuration_errors(env, "Linux", "aarch64")
    assert messages
    assert not any(secret in " ".join(messages) for secret in
                   ("short-secret", "user:password", "secret=private"))

def test_refuses_x86_or_windows_as_a1():
    assert "ARM64" in PROBE.configuration_errors(config(), "Linux", "x86_64")[0]
    assert "ARM64" in PROBE.configuration_errors(config(), "Windows", "aarch64")[0]


class OllamaFixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _json(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path != "/api/tags":
            self.send_error(404)
            return
        self._json({"models": [{"name": MODEL}] if self.server.model_ready else []})

    def do_POST(self):
        if self.path != "/api/chat":
            self.send_error(404)
            return
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.captured = (payload["model"], payload["messages"][-1]["content"])
        if payload.get("stream") is True:
            data = b"".join(
                (json.dumps(event, ensure_ascii=False) + "\n").encode()
                for event in (
                    {"message": {"content": REPLY}, "done": False},
                    {"message": {"content": ""}, "done": True, "done_reason": "stop"},
                )
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self._json({"message": {"content": REPLY}, "done": True})


@pytest.mark.skipif(sys.platform != "linux", reason="Native Linux OCI smoke; Windows is separate")
def test_real_core_entrypoint_and_turkish_response_transport(tmp_path):
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    with ThreadingHTTPServer(("127.0.0.1", 0), OllamaFixture) as stub:
        stub.model_ready = False
        worker = threading.Thread(target=stub.serve_forever, daemon=True)
        worker.start()
        log = tmp_path / "core.log"
        url = f"http://127.0.0.1:{stub.server_port}"
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("AURA_", "OLLAMA_", "LOCALAPPDATA", "XDG_"))
               and not k.lower().endswith("_proxy")}
        env.update(config(), AURA_CORE_HOST="127.0.0.1", AURA_CORE_PORT=str(port),
                   AURA_BACKGROUND_THINKING_ENABLED="0", AURA_SELF_DISCOVERY_ENABLED="0",
                   AURA_CONTINUOUS_EVOLUTION_ENABLED="0", AURA_CHAT_MEMORY_ENABLED="0",
                   HOME=str(tmp_path), XDG_DATA_HOME=str(tmp_path / "data"),
                   NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
        env.update(AURA_BACKEND_ENDPOINT=url, AURA_OLLAMA_BASE_URL=url)
        try:
            with log.open("wb") as stream, subprocess.Popen(
                [sys.executable, "-m", "aura_core"], cwd=tmp_path, env=env,
                stdout=stream, stderr=subprocess.STDOUT,
            ) as process:
                try:
                    deadline = time.monotonic() + 30
                    while process.poll() is None and time.monotonic() < deadline:
                        if PROBE.health(port, "live", timeout=1):
                            break
                        time.sleep(.15)
                    else:
                        pytest.fail(log.read_text(errors="replace")[-6000:])
                    assert not PROBE.health(port, "ready")
                    stub.model_ready = True
                    ready = subprocess.run(
                        [sys.executable, str(DEPLOY / "oci_core_probe.py"), "wait-ready", "--timeout", "8"],
                        env={**env, "AURA_API_BEARER_TOKEN": ""}, text=True,
                        capture_output=True, timeout=10, check=True,
                    )
                    assert json.loads(ready.stdout)["status"] == "ready"
                    assert not hasattr(stub, "captured")
                    if not PROBE.health(port, "ready"):
                        try:
                            build_opener(ProxyHandler({})).open(
                                f"http://127.0.0.1:{port}/api/health/ready", timeout=5
                            )
                        except HTTPError as error:
                            pytest.fail(f"{error.code}: {error.read().decode()}")
                        pytest.fail("Core answered without the required readiness payload")
                    opener = build_opener(ProxyHandler({}))
                    request = Request(f"http://127.0.0.1:{port}/api/assistant/respond",
                                      data=json.dumps({"message": MESSAGE}).encode(),
                                      headers={"Content-Type": "application/json"})
                    with pytest.raises(HTTPError) as error:
                        opener.open(request, timeout=5)
                    assert error.value.code == 401
                    request.add_header("Authorization", f"Bearer {TOKEN}")
                    with opener.open(request, timeout=10) as response:
                        body = json.load(response)
                    assert body["assistant_reply"] == REPLY
                    assert body["model"] == MODEL
                    assert stub.captured[0] == MODEL
                    assert stub.captured[1].endswith(MESSAGE)
                    measured = subprocess.run(
                        [sys.executable, str(DEPLOY / "oci_core_probe.py"), "accept"],
                        env=env, text=True, capture_output=True, timeout=15, check=True,
                    )
                    report = json.loads(measured.stdout)
                    assert set(report) == {"status", "stage", "first_text_ms", "total_ms"}
                    assert report["status"] == "passed"
                    assert 0 <= report["first_text_ms"] <= report["total_ms"]
                    assert REPLY not in measured.stdout + measured.stderr
                    assert TOKEN not in measured.stdout + measured.stderr
                    assert stub.captured[0] == MODEL
                    assert stub.captured[1].endswith(PROBE._ACCEPTANCE_MESSAGE)
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
        finally:
            stub.shutdown()
            worker.join(timeout=3)


class ProbeFixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, code, body, content_type="application/json", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.health_requests.append((self.path, self.headers.get("Authorization")))
        if self.path == "/api/health/live":
            self.send(200, b'{"status":"ok"}')
        elif self.path == "/api/health/ready":
            self.server.ready_checks += 1
            available = self.server.ready or self.server.ready_checks >= self.server.ready_after
            status = b'"ready"' if available else b'"unavailable"'
            self.send(200, b'{"status":' + status + b'}')
        else:
            self.server.redirect_reached = True
            self.send(404, b'{}')

    def do_POST(self):
        self.server.captured = (
            self.path,
            self.headers.get("Authorization"),
            json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
        )
        if self.server.redirect:
            self.send(302, b"", headers={"Location": self.server.redirect})
            return
        self.send(200, self.server.reply, "application/x-ndjson")


@pytest.fixture
def probe_fixture():
    with ThreadingHTTPServer(("127.0.0.1", 0), ProbeFixture) as server:
        server.ready = True
        server.ready_checks = 0
        server.ready_after = float("inf")
        server.health_requests = []
        server.reply = b'{"delta":"deneme-cevabi"}\n{"done":true,"finish_reason":"stop"}\n'
        server.redirect = None
        server.captured = None
        server.redirect_reached = False
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join(timeout=3)


def test_accept_cli_positive_contract(probe_fixture):
    env = dict(os.environ, AURA_CORE_PORT=str(probe_fixture.server_port), AURA_API_BEARER_TOKEN=TOKEN)
    output = subprocess.run([sys.executable, str(DEPLOY / "oci_core_probe.py"), "accept"],
                            env=env, text=True, capture_output=True, timeout=5, check=True)
    report = json.loads(output.stdout)
    assert report["status"] == "passed"
    assert 0 <= report["first_text_ms"] <= report["total_ms"]
    assert TOKEN not in output.stdout + output.stderr
    assert "deneme-cevabi" not in output.stdout + output.stderr
    path, auth, payload = probe_fixture.captured
    assert path == "/api/assistant/respond/stream"
    assert auth == f"Bearer {TOKEN}"
    assert payload == {"message": PROBE._ACCEPTANCE_MESSAGE}


def test_accept_gates_conversation_on_readiness(probe_fixture):
    probe_fixture.ready = False
    report, passed = PROBE.accept(probe_fixture.server_port, TOKEN, 5)
    assert not passed
    assert report == {"status": "failed", "stage": "ready"}
    assert probe_fixture.captured is None


@pytest.mark.parametrize("reply", [
    b'{"delta":"test"}\n',
    b'{"delta":"test"}\n{"done":true,"finish_reason":"length"}\n',
    b'{"status":"waiting"}\n{"done":true,"finish_reason":"stop"}\n',
    b'{"error":"unavailable","message":"should-not-be-emitted"}\n',
    b'{"delta":"test"}\n{"done":true,"finish_reason":"stop"}',
    b'[' + b' ' * (128 * 1024) + b']\n',
])
def test_accept_rejects_incomplete_or_invalid_streams(probe_fixture, reply):
    probe_fixture.reply = reply
    report, passed = PROBE.accept(probe_fixture.server_port, TOKEN, 5)
    assert not passed
    assert report == {"status": "failed", "stage": "conversation"}


def test_accept_does_not_follow_redirect(probe_fixture):
    probe_fixture.redirect = f"http://127.0.0.1:{probe_fixture.server_port}/unexpected"
    report, passed = PROBE.accept(probe_fixture.server_port, TOKEN, 5)
    assert not passed
    assert report == {"status": "failed", "stage": "conversation"}
    assert not probe_fixture.redirect_reached


def test_wait_ready_cli_recovers_without_using_credentials(probe_fixture):
    probe_fixture.ready = False
    probe_fixture.ready_after = 2
    env = dict(os.environ, AURA_CORE_PORT=str(probe_fixture.server_port), AURA_API_BEARER_TOKEN="")
    run = subprocess.run(
        [sys.executable, str(DEPLOY / "oci_core_probe.py"), "wait-ready", "--timeout", "4"],
        env=env, text=True, capture_output=True, timeout=6, check=True,
    )
    report = json.loads(run.stdout)
    assert report["status"] == report["stage"] == "ready"
    assert report["attempts"] == 2
    assert probe_fixture.captured is None
    assert probe_fixture.health_requests == [
        (f"/api/health/{stage}", None) for stage in ("live", "ready", "live", "ready")
    ]


@pytest.mark.parametrize("live", [False, True])
def test_wait_ready_timeout_distinguishes_live_from_ready(monkeypatch, live):
    now = 0.0
    calls: list[tuple[str, float, float]] = []

    def advance(seconds):
        nonlocal now
        now += seconds

    def health(_port, stage, timeout):
        calls.append((stage, now, timeout))
        return bool(live and stage == "live")

    monkeypatch.setattr(PROBE, "time", SimpleNamespace(monotonic=lambda: now, sleep=advance))
    monkeypatch.setattr(PROBE, "health", health)
    report, ok = PROBE.wait_ready(8000, 3)
    assert not ok
    assert report == {
        "status": "timed_out", "stage": "ready" if live else "live",
        "attempts": 6, "elapsed_ms": 3000,
    }
    assert all(0 <= at < 3 and 0 < timeout <= min(2, 3 - at) for _, at, timeout in calls)
