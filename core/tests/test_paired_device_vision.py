from __future__ import annotations

import asyncio
import base64
import json
import struct
import zlib

import httpx
import pytest
from fastapi import FastAPI

from aura_core.application import paired_device_vision as module
from aura_core.kernel.permissions import AuthorizationDecision

KEY = "aura-chat-" + "x" * 43
AUTH = {"X-AURA-Conversation-Token": KEY}
PIN, TAG = "a" * 64, "qwen2.5vl:3b"
ENDPOINT = "http://127.0.0.1:11434"


def _chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


def _png(width=1):
    return b"\x89PNG\r\n\x1a\n" + b"".join((
        _chunk(b"IHDR", struct.pack(">IIBBBBB", width, 1, 8, 2, 0, 0, 0)),
        _chunk(b"IDAT", zlib.compress(b"\0\xff\0\0")),
        _chunk(b"IEND", b""),
    ))


def _setup(tmp_path, monkeypatch, *, config=None, endpoint=ENDPOINT, inventory=None, metadata=None, reply=None):
    settings = tmp_path / "vision.json"
    settings.write_text(json.dumps(config if config is not None else {
        "version": 1, "model": TAG, "manifest_sha256": PIN,
    }))
    settings.chmod(0o600)
    records = []
    real_client = httpx.AsyncClient

    def responder(request):
        assert request.url.host == "127.0.0.1"
        assert request.headers.get("Authorization") is None
        contents = json.loads(request.content) if request.content else None
        path = request.url.path
        records.append((path, contents))
        if path == "/api/tags":
            return httpx.Response(200, json=inventory if inventory is not None else {
                "models": [{"name": TAG, "model": TAG, "size": 1, "digest": PIN}],
            })
        if path == "/api/show":
            assert contents == {"model": TAG}
            return httpx.Response(200, json=metadata if metadata is not None else {
                "capabilities": ["vision"], "model_info": {"architecture": "qwen2.5vl"},
            })
        assert path == "/api/chat"
        assert contents["model"] == TAG and contents["stream"] is False
        assert contents["options"] == {"temperature": 0, "num_predict": 192}
        assert contents["messages"][0]["images"] == [base64.b64encode(_png()).decode()]
        assert "Kadraj insan veya belge" in contents["messages"][0]["content"]
        assert set(contents) == {"model", "stream", "format", "messages", "options"}
        return httpx.Response(200, json=reply if reply is not None else {
            "model": TAG, "done": True, "done_reason": "stop",
            "message": {"content": '{"status":"observed","description":"Kırmızı bir nesne."}'},
        })

    def backend_client(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        return real_client(transport=httpx.MockTransport(responder), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", backend_client)
    app = FastAPI()
    module.install(app, str(settings), KEY, endpoint)

    def access(host="127.0.0.1"):
        return real_client(transport=httpx.ASGITransport(app=app, client=(host, 30011)), base_url="http://core.test")

    return access, records


def test_paired_vision_uses_governed_model_and_status_never_sends_image(tmp_path, monkeypatch):
    make, records = _setup(tmp_path, monkeypatch)
    async def run():
        async with make() as c:
            status = await c.post(module.STATUS, headers=AUTH, json={})
            assert status.json() == {"available": True}
            assert [name for name, _ in records] == ["/api/tags", "/api/show"]
            response = await c.post(module.VISION, headers={**AUTH, "Content-Type": "image/png"}, content=_png())
            assert response.status_code == 200 and response.json() == {"description": "Kırmızı bir nesne."}
            assert response.headers["Cache-Control"] == "no-store"
    asyncio.run(run())
    assert [name for name, _ in records] == ["/api/tags", "/api/show", "/api/tags", "/api/show", "/api/chat"]


def test_paired_vision_rejects_nonloopback_access_media_and_bad_dimensions_without_backend(tmp_path, monkeypatch):
    make, records = _setup(tmp_path, monkeypatch)
    async def run():
        async with make("192.0.2.1") as outside, make() as local:
            assert (await outside.post(module.STATUS, headers=AUTH, json={})).status_code == 401
            assert (await local.post(module.VISION, headers={"Content-Type": "image/png"}, content=_png())).status_code == 401
            assert (await local.post(module.VISION, headers=AUTH, content=_png())).status_code == 415
            headers = {**AUTH, "Content-Type": "image/png"}
            assert (await local.post(module.VISION, headers=headers, content=_png(1025))).status_code == 422
            assert (await local.post(module.VISION, headers=headers, content=_png()+b"x")).status_code == 422
            assert (await local.post(module.VISION, headers=headers, content=b"x" * (module.MAX_IMAGE+1))).status_code == 413
    asyncio.run(run())
    assert records == []


@pytest.mark.parametrize("kwargs,expected", [
    ({"inventory": {"models": [{"name": TAG, "digest": "b" * 64, "size": 2}]}}, ["/api/tags"]),
    ({"inventory": {"models": [{"name": TAG, "model": "other:3b", "digest": PIN, "size": 2}]}}, ["/api/tags"]),
    ({"metadata": {"capabilities": ["vision"], "model_info": {"x": 1}, "remote_host": "https://example.test"}},
     ["/api/tags", "/api/show"]),
    ({"metadata": {"capabilities": ["completion"], "model_info": {"x": 1}}}, ["/api/tags", "/api/show"]),
    ({"endpoint": "http://192.0.2.1:11434"}, []),
    ({"config": {"version": 1, "model": "qwen2.5vl:cloud", "manifest_sha256": PIN}}, []),
])
def test_unverified_backend_never_receives_image(tmp_path, monkeypatch, kwargs, expected):
    make, records = _setup(tmp_path, monkeypatch, **kwargs)
    async def run():
        async with make() as c:
            response = await c.post(module.VISION, headers={**AUTH, "Content-Type": "image/png"}, content=_png())
            assert response.status_code == 503
    asyncio.run(run())
    assert [name for name, _ in records] == expected


def test_paired_vision_permission_denial_never_contacts_backend(tmp_path, monkeypatch):
    make, records = _setup(tmp_path, monkeypatch)
    add_policy = module.PermissionEngine.add_policy
    from dataclasses import replace
    monkeypatch.setattr(module.PermissionEngine, "add_policy",
                        lambda self, policy: add_policy(self, replace(policy, decision=AuthorizationDecision.DENY)))
    async def run():
        async with make() as c:
            response = await c.post(module.VISION, headers={**AUTH, "Content-Type": "image/png"}, content=_png())
            assert response.status_code == 403
    asyncio.run(run())
    assert records == []


@pytest.mark.parametrize("content", ['{"status":"observed","description":"x","url":"https://example.test"}',
                                    '{"status":"observed","description":"bir","description":"iki"}',
                                    '{"status":"observed","description":"\\u0000"}',
                                    "### raw description"])
def test_product_result_rejects_unexpected_or_ambiguous_shape(content):
    with pytest.raises(ValueError):
        module._description(content)


@pytest.mark.parametrize(("version", "detector_name"),
                         [(2, "DeviceProductDetector"), (3, "DeviceProductDetectorYoloX")])
def test_cpu_detector_is_opt_in_authorized_and_offline(tmp_path, monkeypatch, version, detector_name):
    from pathlib import Path
    from types import ModuleType
    import sys

    detections = []
    detector_module = ModuleType("aura_core.application.device_product_detector")

    class Fixture:
        def __init__(self, path, digest):
            if path != Path("/private/public-model.onnx") or digest != PIN:
                raise ValueError("Invalid fixture pin")

        def detect(self, image):
            detections.append(image)
            return "Olası nesne: fincan."

    setattr(detector_module, detector_name, Fixture)
    monkeypatch.setitem(sys.modules, detector_module.__name__, detector_module)
    config = {"version": version, "model_path": "/private/public-model.onnx", "model_sha256": PIN}
    make, backend = _setup(tmp_path, monkeypatch, config=config)

    async def run():
        from aura_core.providers.ollama_vision_mcp import ImageUnderstandingDenied
        from aura_core.providers.product_detector_mcp import ProductDetectorMCP

        with pytest.raises(ImageUnderstandingDenied):
            await ProductDetectorMCP(Fixture(Path(config["model_path"]), PIN)).call_tool("describe_image")
        async with make() as c:
            assert (await c.post(module.STATUS, headers=AUTH, json={})).json() == {"available": True}
            assert detections == []
            assert (await c.post(module.VISION, content=_png())).status_code == 401
            headers = {**AUTH, "Content-Type": "image/png"}
            response = await c.post(module.VISION, headers=headers, content=_png())
            assert response.status_code == 200 and response.json() == {"description": "Olası nesne: fincan."}
        assert detections == [_png()] and backend == []
    asyncio.run(run())


def test_bad_cpu_model_leaves_device_vision_unavailable(tmp_path, monkeypatch):
    from types import ModuleType
    import sys

    detector_module = ModuleType("aura_core.application.device_product_detector")

    def rejected(*args):
        raise ValueError("Rejected model pin")

    detector_module.DeviceProductDetector = rejected
    monkeypatch.setitem(sys.modules, detector_module.__name__, detector_module)
    make, backend = _setup(tmp_path, monkeypatch, config={
        "version": 2, "model_path": "/private/untrusted.onnx", "model_sha256": PIN,
    })

    async def run():
        async with make() as c:
            assert (await c.post(module.STATUS, headers=AUTH, json={})).json() == {"available": False}
            headers = {**AUTH, "Content-Type": "image/png"}
            assert (await c.post(module.VISION, headers=headers, content=_png())).status_code == 503
    asyncio.run(run())
    assert backend == []
