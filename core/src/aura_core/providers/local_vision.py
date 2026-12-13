"""Local-only Ollama vision provider (Qwen-VL/LLaVA compatible)."""
from __future__ import annotations

import asyncio
import base64
import hmac
import re
import ipaddress
from urllib.parse import urlparse

import httpx

from aura_core.application.local_model_readiness_api import _bounded_json, _endpoint, _tag


def _validate_local_endpoint(base_url: str) -> str:
    parsed = urlparse(base_url)
    if parsed.scheme != "http" or not parsed.hostname:
        raise ValueError("vision endpoint must be an explicit local HTTP URL")
    host = parsed.hostname.casefold()
    allowed = host in {"localhost"} 
    try:
        allowed = allowed or ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    if not allowed:
        raise ValueError("cloud and non-loopback vision endpoints are forbidden")
    if parsed.username or parsed.password:
        raise ValueError("credentials in endpoint URLs are forbidden")
    return base_url.rstrip("/")


class LocalOllamaVisionProvider:
    def __init__(self, *, model: str = "qwen2.5vl:3b", base_url: str = "http://127.0.0.1:11434", timeout: float = 60.0,
                 manifest_sha256: str | None = None) -> None:
        if not 1 <= timeout <= 180:
            raise ValueError("timeout must be between 1 and 180 seconds")
        self.model = model
        self.base_url = _validate_local_endpoint(base_url)
        self.timeout = timeout
        self.manifest_sha256 = manifest_sha256
        if manifest_sha256 is not None:
            endpoint = _endpoint(base_url)
            if (endpoint is None or _tag(model) != model
                    or model.casefold().endswith(("-cloud", ":cloud"))
                    or not isinstance(manifest_sha256, str)
                    or not re.fullmatch(r"[a-f0-9]{64}", manifest_sha256, flags=re.ASCII)):
                raise ValueError("Vision requires a pinned local model and explicit loopback endpoint")
            self.base_url = endpoint.removesuffix("/api/tags")

    async def _verify_pin(self, client):
        inventory = await _bounded_json(client, "GET", self.base_url + "/api/tags")
        rows = inventory.get("models") if isinstance(inventory, dict) else None
        if not isinstance(rows, list) or len(rows) > 512:
            raise ValueError("Invalid local model inventory")
        records = [row for row in rows if isinstance(row, dict)
                   and self.model in (_tag(row.get("model")), _tag(row.get("name")))]
        if len(records) != 1:
            raise ValueError("Pinned vision model is not uniquely installed")
        record = records[0]
        digest = record.get("digest")
        if (any(_tag(record[key]) != self.model for key in ("name", "model") if key in record)
                or not isinstance(digest, str)
                or not hmac.compare_digest(digest.removeprefix("sha256:").encode(), self.manifest_sha256.encode())
                or type(record.get("size")) is not int or record["size"] <= 0
                or any(record.get(key) for key in ("remote_host", "remote_model"))):
            raise ValueError("Pinned local vision manifest changed")
        metadata = await _bounded_json(client, "POST", self.base_url + "/api/show", payload={"model": self.model})
        if (not isinstance(metadata, dict)
                or any(metadata.get(key) for key in ("remote_host", "remote_model", "error"))
                or not isinstance(metadata.get("capabilities"), list) or "vision" not in metadata["capabilities"]
                or not isinstance(metadata.get("model_info"), dict) or not metadata["model_info"]):
            raise ValueError("Pinned model has no verified local vision capability")

    async def verify_installed(self):
        if self.manifest_sha256 is None:
            raise ValueError("An exact model identity is required")
        async with asyncio.timeout(4), httpx.AsyncClient(
            timeout=3, trust_env=False, follow_redirects=False,
        ) as client:
            await self._verify_pin(client)

    async def _analyze_pinned(self, prompt, encoded):
        async with asyncio.timeout(self.timeout), httpx.AsyncClient(
            timeout=self.timeout, trust_env=False, follow_redirects=False,
        ) as client:
            async with asyncio.timeout(4):
                await self._verify_pin(client)
            payload = await _bounded_json(client, "POST", self.base_url + "/api/chat", payload={
                "model": self.model, "stream": False, "format": "json",
                "messages": [{"role": "user", "content": prompt, "images": [encoded]}],
                "options": {"temperature": 0, "num_predict": 192},
            })
        message = payload.get("message") if isinstance(payload, dict) else None
        if (not isinstance(message, dict) or message.get("tool_calls")
                or payload.get("done") is not True or payload.get("done_reason") not in (None, "stop")
                or _tag(payload.get("model")) != self.model
                or any(payload.get(key) for key in ("remote_host", "remote_model", "error"))):
            raise ValueError("Invalid bounded local vision reply")
        text = message.get("content")
        if not isinstance(text, str) or not 1 <= len(text.strip().encode("utf-8")) <= 4096:
            raise ValueError("Pinned model returned no bounded vision text")
        return text.strip()

    async def analyze(self, *, image_bytes: bytes, prompt: str, verify_local_vision_model: bool = False) -> str:
        if not image_bytes or len(image_bytes) > 8 * 1024 * 1024:
            raise ValueError("image must be between 1 byte and 8 MiB")
        prompt = prompt.strip()
        if not prompt or len(prompt) > 4000:
            raise ValueError("prompt must contain 1..4000 characters")
        encoded = base64.b64encode(image_bytes).decode("ascii")
        if self.manifest_sha256 is not None:
            return await self._analyze_pinned(prompt, encoded)
        async with httpx.AsyncClient(timeout=self.timeout, trust_env=False) as client:
            if verify_local_vision_model:
                # A loopback Ollama can still route to Ollama Cloud. Check the
                # loaded manifest before handing it any image, including aliases.
                name = self.model.strip().lower()
                if not name or name.endswith(("-cloud", ":cloud")):
                    raise RuntimeError("camera requires a local vision model")
                metadata = await client.post(self.base_url + "/api/show", json={"model": self.model})
                metadata.raise_for_status()
                model = metadata.json()
                if (not isinstance(model, dict) or model.get("remote_host") or model.get("remote_model")
                        or not isinstance(model.get("capabilities"), list) or "vision" not in model["capabilities"]
                        or not isinstance(model.get("model_info"), dict) or not model["model_info"]):
                    raise RuntimeError("camera requires a verifiably local vision model")
            response = await client.post(
                self.base_url + "/api/chat",
                json={
                    "model": self.model,
                    "stream": False,
                    "format": "json",
                    "messages": [{"role": "user", "content": prompt, "images": [encoded]}],
                    "options": {"temperature": 0},
                },
            )
            response.raise_for_status()
            payload = response.json()
        if verify_local_vision_model and (payload.get("remote_host") or payload.get("remote_model")):
            raise RuntimeError("provider unexpectedly reported remote vision inference")
        content = payload.get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("local vision provider returned no message content")
        return content.strip()
