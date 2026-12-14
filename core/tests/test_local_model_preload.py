import asyncio
import json

import httpx
import pytest

from aura_core.application.local_model_preload import preload_local_chat_model
from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig

DIGEST = "a" * 64
TAG = "qwen3:4b-instruct-2507-q4_K_M"


def run_preload(monkeypatch, *, digest=DIGEST, endpoint="http://localhost:11434",
                runtime="ollama", records=None, load=None, inventory_status=200):
    requests = []
    original = httpx.AsyncClient
    if records is None:
        records = [{"name": TAG, "model": TAG, "digest": DIGEST, "size": 1}]
    if load is None:
        load = {"model": TAG, "done": True, "done_reason": "load", "response": ""}

    def handle(request):
        requests.append(request)
        if request.method == "GET":
            return httpx.Response(inventory_status, json={"models": records},
                                  headers={"location": "https://example.test/api/tags"})
        return httpx.Response(200, json=load)

    def client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return original(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    call = preload_local_chat_model(
        RuntimeConfig(model=TAG, runtime=runtime), BackendConfig(endpoint=endpoint), digest)
    return call, requests


def test_preload_only_sends_model_without_prompt_or_history(monkeypatch):
    call, requests = run_preload(monkeypatch)
    asyncio.run(call)
    assert [(r.method, str(r.url)) for r in requests] == [
        ("GET", "http://127.0.0.1:11434/api/tags"), ("POST", "http://127.0.0.1:11434/api/generate")]
    assert json.loads(requests[1].content) == {"model": TAG, "stream": False, "keep_alive": "5m"}


def test_preload_is_opt_in(monkeypatch):
    call, requests = run_preload(monkeypatch, digest="")
    asyncio.run(call)
    assert requests == []


@pytest.mark.parametrize("kwargs", [
    {"runtime": "mock"}, {"endpoint": "http://localhost:11434/wrong"},
    {"endpoint": "http://192.0.2.1:11434"}, {"endpoint": "http://localhost@192.0.2.1:11434"},
    {"digest": "not-a-digest"},
])
def test_preload_never_uses_untrusted_configuration(monkeypatch, kwargs):
    call, requests = run_preload(monkeypatch, **kwargs)
    with pytest.raises(RuntimeError, match="requires"):
        asyncio.run(call)
    assert requests == []


@pytest.mark.parametrize("kwargs", [
    {"records": []},
    {"inventory_status": 307},
    {"records": [{"name": TAG, "model": "another", "digest": DIGEST, "size": 1}]},
    {"records": [{"name": TAG, "digest": "b" * 64, "size": 1}]},
    {"records": [{"name": TAG, "digest": DIGEST, "size": 0}]},
    {"records": [{"name": TAG, "digest": DIGEST, "size": 1, "remote_model": "cloud"}]},
])
def test_preload_blocks_missing_mismatch_remote_and_redirect(monkeypatch, kwargs):
    call, requests = run_preload(monkeypatch, **kwargs)
    with pytest.raises(RuntimeError, match="could not be preloaded"):
        asyncio.run(call)
    assert len(requests) == 1


def test_unexpected_provider_answer_does_not_confirm_readiness(monkeypatch):
    call, requests = run_preload(monkeypatch, load={"model": TAG, "done": True, "response": "unexpected"})
    with pytest.raises(RuntimeError, match="could not be preloaded"):
        asyncio.run(call)
    assert len(requests) == 2


def test_explicit_prefill_sends_only_supported_public_static_messages(monkeypatch):
    from aura_core.application import local_model_preload as preload
    from aura_core.application.context_synthesizer import ContextSynthesizer
    from aura_core.application.owner_chat_prompt import owner_chat_system_prefix
    from aura_core.application.persona_policy import PersonaPolicy

    seen = []
    original = httpx.AsyncClient
    pin = preload._PREFIX_DIGEST

    def request(http_request):
        seen.append(http_request)
        route = http_request.url.path
        if route == "/api/tags":
            payload = {"models": [{"name": TAG, "digest": pin, "size": 1}]}
        elif route == "/api/generate":
            payload = {"model": TAG, "done": True, "done_reason": "load"}
        else:
            assert route == "/api/chat"
            payload = {"model": TAG, "done": True, "done_reason": "length", "eval_count": 1}
        return httpx.Response(200, json=payload)

    def client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return original(transport=httpx.MockTransport(request), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    asyncio.run(preload.preload_local_chat_model(
        RuntimeConfig(model=TAG, runtime="ollama"), BackendConfig(endpoint="http://localhost:11434"),
        pin, prefix_prefill=True,
    ))
    assert [r.url.path for r in seen] == ["/api/tags", "/api/generate", "/api/chat"]
    assert {r.url.host for r in seen} == {"127.0.0.1"}
    payload = json.loads(seen[-1].content)
    result = ContextSynthesizer().synthesize(
        message="Private question", memories=("Private memory",), research_context="Private evidence",
    )
    assert payload["messages"] == [
        {"role": "system", "content": owner_chat_system_prefix(result.system_prompt, PersonaPolicy())},
        {"role": "user", "content": "Bağlantı hazır mı?"},
    ]
    assert "Private" not in json.dumps(payload)
    assert payload["options"] == {"num_predict": 1, "temperature": 0.0}
    assert payload["think"] is False and "tools" not in payload


def test_prefill_rejects_unknown_digest_before_network(monkeypatch):
    from aura_core.application.local_model_preload import preload_local_chat_model

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: pytest.fail("unexpected network"))
    with pytest.raises(RuntimeError, match="pinned manifest"):
        asyncio.run(preload_local_chat_model(
            RuntimeConfig(model=TAG, runtime="ollama"), BackendConfig(endpoint="http://localhost:11434"),
            DIGEST, prefix_prefill=True,
        ))


def test_prefill_opt_in_startup_never_repeats(monkeypatch):
    from aura_core.application import local_model_preload as preload

    calls = []

    async def record(*args, **kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(preload, "_STARTED", False)
    monkeypatch.setattr(preload, "preload_local_chat_model", record)
    monkeypatch.setenv("AURA_LOCAL_OWNER_PREFIX_PREFILL", "1")
    monkeypatch.setenv("AURA_LOCAL_CHAT_PRELOAD_SHA256", preload._PREFIX_DIGEST)
    monkeypatch.setenv("AURA_RUNTIME", "ollama")
    monkeypatch.setenv("AURA_MODEL", TAG)
    preload.preload_from_environment()
    with pytest.raises(RuntimeError, match="already attempted"):
        preload.preload_from_environment()
    assert calls == [{"prefix_prefill": True}]


def test_device_voice_preload_checks_resident_voice_digest_without_generating(monkeypatch):
    from aura_core.application.local_model_preload import preload_device_voice_from_environment

    voice = "qwen2.5:0.5b-instruct-q4_K_M"
    other_digest = "b" * 64
    seen = []
    original = httpx.AsyncClient
    resident = {"name": voice, "model": voice, "digest": other_digest, "size": 1}

    def handle(request):
        seen.append((request.method, request.url.path, json.loads(request.content) if request.content else None))
        assert request.url.host == "127.0.0.1"
        return httpx.Response(200, json={
            "/api/tags": {"models": [{"name": TAG, "digest": DIGEST, "size": 1}, resident]},
            "/api/generate": {"model": voice, "done": True, "done_reason": "load"},
            "/api/ps": {"models": [resident]},
        }[request.url.path])

    def client(**kwargs):
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return original(transport=httpx.MockTransport(handle), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    monkeypatch.setenv("AURA_RUNTIME", "ollama")
    monkeypatch.setenv("AURA_MODEL", TAG)
    monkeypatch.setenv("AURA_DEVICE_VOICE_MODEL", voice)
    monkeypatch.setenv("AURA_DEVICE_VOICE_MODEL_SHA256", other_digest)
    preload_device_voice_from_environment()
    assert seen == [
        ("GET", "/api/tags", None),
        ("POST", "/api/generate", {"model": voice, "stream": False, "keep_alive": "5m"}),
        ("GET", "/api/ps", None),
    ]


@pytest.mark.parametrize("override", [
    {"AURA_LOCAL_CHAT_PRELOAD_SHA256": DIGEST},
    {"AURA_LOCAL_OWNER_PREFIX_PREFILL": "1"},
    {"AURA_DEVICE_VOICE_MODEL": TAG},
    {"AURA_DEVICE_VOICE_MODEL_SHA256": ""},
])
def test_device_voice_preload_conflicts_fail_before_network(monkeypatch, override):
    from aura_core.application.local_model_preload import preload_device_voice_from_environment

    defaults = {"AURA_RUNTIME": "ollama", "AURA_MODEL": TAG,
                "AURA_DEVICE_VOICE_MODEL": "qwen2.5:0.5b-instruct-q4_K_M",
                "AURA_DEVICE_VOICE_MODEL_SHA256": "b" * 64}
    for key, value in (defaults | override).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: pytest.fail("unexpected network"))
    with pytest.raises(RuntimeError, match="voice warm-up"):
        preload_device_voice_from_environment()


@pytest.mark.parametrize("rows", [
    [],
    [{"name": TAG, "digest": "b" * 64}],
    [{"name": TAG, "digest": DIGEST, "remote_model": "cloud"}],
    [{"name": TAG, "digest": DIGEST}, {"name": TAG, "digest": DIGEST}],
])
def test_preload_resident_rejects_mismatch_or_eviction(monkeypatch, rows):
    original = httpx.AsyncClient

    def handle(request):
        return httpx.Response(200, json={
            "/api/tags": {"models": [{"name": TAG, "digest": DIGEST, "size": 1}]},
            "/api/generate": {"model": TAG, "done": True, "done_reason": "load"},
            "/api/ps": {"models": rows},
        }[request.url.path])

    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **opts: original(transport=httpx.MockTransport(handle), **opts))
    with pytest.raises(RuntimeError, match="could not be preloaded"):
        asyncio.run(preload_local_chat_model(
            RuntimeConfig(model=TAG, runtime="ollama"), BackendConfig(), DIGEST, require_resident=True,
        ))
