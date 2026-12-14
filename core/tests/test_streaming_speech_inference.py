"""Streaming Ollama token safety and Turkish TTS normalization regressions."""
from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import sys
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from aura_core.application.api import create_api
from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig
from aura_core.contracts.messages import InferenceRequest
from aura_core.runtime.adapter import AdapterBackend
from aura_core.runtime.transport import HttpJsonTransport


def speech_cleaner():
    from aura_core.tts.text import clean_for_speech
    return clean_for_speech

def test_speech_cleaner_strips_markdown_links_and_urls_without_losing_turkish():
    clean = speech_cleaner()
    sample = (
        "# **Kaynaklar**\n"
        "1. **Birinci gelişme:** Türkçe *özet*. [Kaynak](https://example.org/doc)\n"
        "2. İkinci gelişme: www.example.com\n"
        "```python\nprint('not spoken')\n```\n"
        "3. **Üçüncü gelişme:** Tamamlandı. [1]"
    )
    result = clean(sample)
    assert "yıldız" not in result.lower()
    assert "Birinci gelişme" in result
    assert "İkinci gelişme" in result
    assert "Üçüncü gelişme" in result
    assert "**" not in result and "https:" not in result
    assert "print" not in result


def test_transport_parses_genuine_ollama_ndjson_without_aggregating():
    class DummyResponse:
        def raise_for_status(self):
            pass
        def iter_lines(self):
            yield json.dumps({"message": {"content": "Merhaba "}, "done": False})
            yield json.dumps({"message": {"content": "AURA"}, "done": False})
            yield json.dumps({"done": True, "done_reason": "stop"})
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
    class DummyClient:
        def __init__(self, **kwargs):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def stream(self, method, endpoint, json):
            assert method == "POST"
            assert json["stream"] is True
            return DummyResponse()
    with patch("aura_core.runtime.transport.httpx.Client", DummyClient):
        events = list(HttpJsonTransport().post_stream_json(
            "http://127.0.0.1:11434/api/chat", {"stream": True}, 30
        ))
    assert len(events) == 3
    assert events[-1]["done"] is True


def test_runtime_stream_keeps_chunks_separate_and_no_thoughts(monkeypatch):
    monkeypatch.setenv("AURA_OLLAMA_FAST_RESPONSE", "1")
    class Transport:
        def post_stream_json(self, endpoint, payload, timeout):
            assert payload["stream"] is True
            assert payload["think"] is False
            yield {"message": {"content": "Birinci. ", "thinking": "private"}, "done": False}
            yield {"message": {"content": "İkinci. Üçüncü."}, "done": False}
            yield {"done": True, "done_reason": "stop"}
    backend = AdapterBackend(BackendConfig(), Transport())
    events = list(backend.infer_stream(InferenceRequest(
        model="qwen3:latest", messages=[{"role": "user", "content": "Üç gelişme"}]
    )))
    assert [e["delta"] for e in events if "delta" in e] == [
        "Birinci. ", "İkinci. Üçüncü.",
    ]
    assert events[-1] == {"done": True, "finish_reason": "stop"}
    assert all("thinking" not in event for event in events)


def test_stream_endpoint_requires_auth_and_delivers_all_three_events():
    class Transport:
        def post_json(self, *args, **kwargs):
            return {"message": {"content": "fallback"}, "done": True}
        def get_json(self, *args, **kwargs):
            return {"models": []}
        def post_stream_json(self, endpoint, payload, timeout):
            yield {"message": {"content": "Birinci. "}, "done": False}
            yield {"message": {"content": "İkinci. "}, "done": False}
            yield {"message": {"content": "Üçüncü."}, "done": False}
            yield {"done": True, "done_reason": "stop"}
    app = create_api(
        RuntimeConfig(runtime="ollama", model="test", max_tokens=None),
        backend_config=BackendConfig(endpoint="http://127.0.0.1:11434"),
        transport=Transport(),
    )
    app.state.http_bearer_token = "t" * 40
    app.state.http_principal_id = "local_owner"
    unauthorized = TestClient(app).post(
        "/api/assistant/respond/stream", json={"message": "Üç gelişmeyi anlat"}
    )
    assert unauthorized.status_code == 401
    response = TestClient(app).post(
        "/api/assistant/respond/stream",
        json={"message": "Üç gelişmeyi anlat"},
        headers={"Authorization": "Bearer " + "t" * 40},
    )
    assert response.status_code == 200, response.text
    chunks = [json.loads(line) for line in response.text.splitlines()]
    assert "".join(c["delta"] for c in chunks if "delta" in c) == "Birinci. İkinci. Üçüncü."
    assert chunks[-1]["done"] is True


def test_ollama_model_normalization_accepts_provider_prefix_and_preserves_tags():
    from aura_core.runtime.adapter import normalize_ollama_model
    assert normalize_ollama_model("ollama/qwen3") == "qwen3:latest"
    assert normalize_ollama_model("qwen3") == "qwen3:latest"
    assert normalize_ollama_model("qwen2.5:7b-instruct") == "qwen2.5:7b-instruct"


def test_stream_ignores_thinking_only_chunks_without_dropping_content():
    class Transport:
        def post_stream_json(self, endpoint, payload, timeout):
            assert payload["model"] == "qwen3:latest"
            yield {"message": {"thinking": "private"}, "done": False}
            yield {"message": {"content": "Merhaba"}, "done": False}
            yield {"done": True, "done_reason": "stop"}

    backend = AdapterBackend(BackendConfig(), Transport())
    result = list(backend.infer_stream(InferenceRequest(
        model="ollama/qwen3", messages=[{"role": "user", "content": "Merhaba"}],
    )))
    assert result == [{"delta": "Merhaba"}, {"done": True, "finish_reason": "stop"}]


def test_missing_ollama_model_error_is_classified_without_exposing_backend_body():
    from aura_core.runtime.errors import BackendUnavailableError
    import pytest

    def handle(request):
        return httpx.Response(404, json={"error": "secret file path"})

    transport = httpx.MockTransport(handle)
    with patch("aura_core.runtime.transport.httpx.Client",
               return_value=httpx.Client(transport=transport)):
        with pytest.raises(BackendUnavailableError, match="Ollama model"):
            list(HttpJsonTransport().post_stream_json(
                "http://127.0.0.1:11434/api/chat", {"stream": True}, 30
            ))


def test_disconnecting_assistant_stream_closes_blocked_native_model_socket(monkeypatch):
    """Real Core ASGI disconnect while its configured HTTP model has sent no tokens."""
    # Local streaming must work even when an ambient proxy is unusable.
    for name in ("ALL_PROXY", "all_proxy", "HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy",
                 "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:1")
    monkeypatch.setenv("AURA_CHAT_MEMORY_ENABLED", "0")

    async def scenario():
        started, closed, disconnect = (asyncio.Event() for _ in range(3))
        backend_requests = []

        async def backend(reader, writer):
            try:
                head = await reader.readuntil(b"\r\n\r\n")
                assert head.startswith(b"POST /api/chat ")
                nbytes = next(int(line.split(b":", 1)[1]) for line in head.split(b"\r\n")
                              if line.lower().startswith(b"content-length:"))
                backend_requests.append(json.loads(await reader.readexactly(nbytes)))
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/x-ndjson\r\n"
                             b"Connection: close\r\n\r\n")
                await writer.drain()
                started.set()
                assert await reader.read(1) == b""
                closed.set()
            finally:
                writer.close()
                await writer.wait_closed()

        async with await asyncio.start_server(backend, "127.0.0.1", 0) as listener:
            port = listener.sockets[0].getsockname()[1]
            app = create_api(RuntimeConfig(runtime="ollama", model="fixture"),
                             backend_config=BackendConfig(endpoint=f"http://127.0.0.1:{port}", timeout=10))
            app.state.http_bearer_token = "t" * 40
            app.state.http_principal_id = "local_owner"
            messages = []

            async def receive():
                if not messages:
                    messages.append("request")
                    return {"type": "http.request", "body": b'{"message":"Merhaba"}', "more_body": False}
                await disconnect.wait()
                return {"type": "http.disconnect"}

            async def send(message):
                messages.append(message["type"])

            path = "/api/assistant/respond/stream"
            scope = {
                "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
                "http_version": "1.1", "method": "POST", "scheme": "http",
                "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
                "headers": [(b"host", b"127.0.0.1:8000"), (b"content-type", b"application/json"),
                            (b"authorization", ("Bearer " + "t" * 40).encode())],
                "client": ("127.0.0.1", 10000), "server": ("127.0.0.1", 8000),
            }
            task = asyncio.create_task(app(scope, receive, send))
            try:
                await asyncio.wait_for(started.wait(), timeout=3)
                disconnect.set()
                await asyncio.wait_for(closed.wait(), timeout=2)
                await asyncio.wait_for(task, timeout=2)
                assert len(backend_requests) == 1 and backend_requests[0]["stream"] is True
                # ASGI can finish just before the detached cleanup's done
                # callback runs. Require bounded successful cleanup, not
                # a particular event-loop callback ordering on CI.
                cleanups = tuple(app.state.assistant_stream_cleanups)
                if cleanups:
                    await asyncio.wait_for(asyncio.gather(*cleanups), timeout=2)
                assert not app.state.assistant_stream_cleanups
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_reviewed_short_is_explicit_owner_only_and_keeps_model(monkeypatch):
    monkeypatch.delenv("AURA_OLLAMA_FAST_RESPONSE", raising=False)
    monkeypatch.setenv("AURA_CHAT_MEMORY_ENABLED", "0")
    payloads = []

    class Transport:
        def post_stream_json(self, endpoint, payload, timeout):
            payloads.append(payload)
            yield {"message": {"content": "Elbette.", "thinking": "private"}, "done": False}
            yield {"done": True, "done_reason": "stop"}

    model = "qwen3:4b-instruct-2507-q4_K_M"
    app = create_api(RuntimeConfig(runtime="ollama", model=model, max_tokens=256),
                     backend_config=BackendConfig(), transport=Transport())
    app.state.http_bearer_token = "t" * 40
    app.state.http_principal_id = "local_owner"
    path = "/api/assistant/respond/stream"
    auth = {"Authorization": "Bearer " + "t" * 40}
    body = {"message": "Merhaba", "reply_style": "reviewed_short"}
    client = TestClient(app)
    assert client.post(path, json=body).status_code == 401
    app.state.http_principal_id = "local_default"
    assert client.post(path, json=body, headers=auth).status_code == 403
    app.state.http_principal_id = "local_owner"
    for extra in ({"history": [{"role": "user", "content": "Geçmiş"}]},
                  {"research_output": {"private": True}}, {"message": "x" * 501},
                  {"message": "  "}, {"reply_style": "anything"}):
        assert client.post(path, json=body | extra, headers=auth).status_code == 422
    assert client.post("/api/assistant/respond", json=body, headers=auth).status_code == 422
    assert not payloads
    # A control-shaped string is passed only as conversation data. It cannot
    # invoke deterministic control, tools, or an alternate model.
    message = "AURA, dur."
    result = client.post(path, json=body | {"message": message}, headers=auth)
    assert result.status_code == 200 and "Elbette." in result.text
    assert "private" not in result.text
    assert payloads[0]["model"] == model
    assert payloads[0]["think"] is False
    assert payloads[0]["options"]["num_predict"] == 48
    assert [turn["role"] for turn in payloads[0]["messages"]] == ["system", "user"]
    assert payloads[0]["messages"][1]["content"] == message

    assert client.post(path, json={"message": "Merhaba"}, headers=auth).status_code == 200
    assert payloads[1]["model"] == model
    assert "think" not in payloads[1]
    assert payloads[1]["options"]["num_predict"] == 256
