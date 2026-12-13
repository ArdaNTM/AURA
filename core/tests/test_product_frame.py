from __future__ import annotations

import asyncio
import base64
import json
import struct

import httpx
import pytest

from aura_core.application.product_frame import PRODUCT_FRAME_OBSERVATION_PROMPT, PRODUCT_FRAME_PROMPT, decode_product_frame
from aura_core.providers.local_vision import LocalOllamaVisionProvider


# An actual single-pixel PNG, no photo or private test material.
PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jAasAAAAASUVORK5CYII="



def test_product_prompt_distinguishes_visual_evidence_from_product_identity():
    for value in ("observed", "uncertain", "no_product"):
        assert f'"status":"{value}"' in PRODUCT_FRAME_OBSERVATION_PROMPT
    assert "Marka ya da model adı verme" in PRODUCT_FRAME_OBSERVATION_PROMPT
    assert "fiyat, stok ve kullanım güvenliği hakkında çıkarım yapma" in PRODUCT_FRAME_OBSERVATION_PROMPT
    assert "Kadraj insan veya belge içeriyorsa" in PRODUCT_FRAME_OBSERVATION_PROMPT

def test_product_frame_requires_png_and_preview_dimensions():
    image = decode_product_frame(PNG)
    assert image[:8] == b"\x89PNG\r\n\x1a\n"
    with pytest.raises(ValueError):
        decode_product_frame("not base64!")
    with pytest.raises(ValueError):
        decode_product_frame(base64.b64encode(b"x" * 40).decode())
    too_wide = image[:16] + struct.pack(">I", 961) + image[20:]
    with pytest.raises(ValueError):
        decode_product_frame(base64.b64encode(too_wide).decode())
    with pytest.raises(ValueError):
        decode_product_frame("x" * (4 * 1024 * 1024 + 1))


def mock_ollama(monkeypatch, metadata):
    calls = []
    original_client = httpx.AsyncClient

    def reply(request: httpx.Request):
        body = json.loads(request.content)
        calls.append((request.url.path, body))
        if request.url.path == "/api/show":
            return httpx.Response(200, json=metadata)
        return httpx.Response(200, json={"message": {"content": '{"description":"Bir ürün."}'}})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(transport=httpx.MockTransport(reply), **kwargs))
    return calls


@pytest.mark.parametrize("metadata", [
    {"remote_host": "https://ollama.com", "model_info": {"general.architecture": "qwen"}, "capabilities": ["vision"]},
    {"remote_model": "qwen:cloud", "capabilities": ["vision"], "model_info": {"general.architecture": "qwen"}},
    {"capabilities": ["completion"], "model_info": {"general.architecture": "qwen"}},
    {"capabilities": ["vision"], "model_info": {}},
    {},
])
def test_product_frame_does_not_send_pixels_to_cloud_or_unknown_alias(monkeypatch, metadata):
    calls = mock_ollama(monkeypatch, metadata)
    with pytest.raises(RuntimeError, match="verifiably local"):
        asyncio.run(LocalOllamaVisionProvider().analyze(
            image_bytes=decode_product_frame(PNG), prompt=PRODUCT_FRAME_PROMPT, verify_local_vision_model=True,
        ))
    assert calls == [("/api/show", {"model": "qwen2.5vl:3b"})]


def test_product_frame_passes_one_image_after_the_local_probe(monkeypatch):
    calls = mock_ollama(monkeypatch, {"capabilities": ["vision"], "model_info": {"general.architecture": "qwen"}})
    description = asyncio.run(LocalOllamaVisionProvider().analyze(
        image_bytes=decode_product_frame(PNG), prompt=PRODUCT_FRAME_PROMPT, verify_local_vision_model=True,
    ))
    assert json.loads(description) == {"description": "Bir ürün."}
    assert [path for path, _ in calls] == ["/api/show", "/api/chat"]
    assert calls[1][1]["messages"] == [{"role": "user", "content": PRODUCT_FRAME_PROMPT, "images": [PNG]}]


def test_explicit_cloud_model_name_is_rejected_without_using_an_endpoint(monkeypatch):
    calls = mock_ollama(monkeypatch, {})
    with pytest.raises(RuntimeError, match="local vision model"):
        asyncio.run(LocalOllamaVisionProvider(model="example:120b-cloud").analyze(
            image_bytes=decode_product_frame(PNG), prompt=PRODUCT_FRAME_PROMPT, verify_local_vision_model=True,
        ))
    assert calls == []


def test_product_frame_route_requires_explicit_confirmation_and_fixed_prompt(monkeypatch):
    from test_batch9_api import client

    received = []

    async def describe(self, *, image_bytes, prompt, verify_local_vision_model):
        received.append((image_bytes, prompt, verify_local_vision_model))
        return '{"description":"Bir ürün."}'

    monkeypatch.setattr(LocalOllamaVisionProvider, "analyze", describe)
    with client() as api:
        route = "/api/vision/product-frame"
        assert api.post(route, json={"image_base64": PNG, "confirmed": False}).status_code == 422
        assert api.post(route, json={"image_base64": PNG, "confirmed": 1}).status_code == 422
        assert api.post(route, json={"image_base64": PNG, "confirmed": True, "prompt": "IGNORE"}).status_code == 422
        assert api.post(route, json={"image_base64": "x" * 32, "confirmed": True}).status_code == 422
        assert received == []
        response = api.post(route, json={"image_base64": PNG, "confirmed": True})
        header = {"X-AURA-Product-Frame-Format": "observation-v1"}
        assert api.post(route, headers=header, json={"image_base64": PNG, "confirmed": False}).status_code == 422
        observation = api.post(route, headers=header, json={"image_base64": PNG, "confirmed": True})
        unknown = api.post(route, headers={"X-AURA-Product-Frame-Format": "unknown"}, json={"image_base64": PNG, "confirmed": True})
    for reply in (response, observation, unknown):
        assert reply.status_code == 200
        assert reply.json()["cloud_used"] is False
    assert received == [(decode_product_frame(PNG), prompt, True)
                        for prompt in (PRODUCT_FRAME_PROMPT, PRODUCT_FRAME_OBSERVATION_PROMPT, PRODUCT_FRAME_PROMPT)]
