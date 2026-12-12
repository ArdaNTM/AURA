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
