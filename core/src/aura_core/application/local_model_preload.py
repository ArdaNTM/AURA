"""Explicit startup-only warm-up for a digest-pinned, installed Ollama chat model."""
from __future__ import annotations

import asyncio
import os
import re

import httpx

from aura_core.application.local_model_readiness_api import _bounded_json, _endpoint, _tag
from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig

_DIGEST = re.compile(r"[a-f0-9]{64}", flags=re.ASCII)


async def preload_local_chat_model(
    config: RuntimeConfig, backend: BackendConfig, expected_digest: str,
) -> None:
    """Load once before ready; never generate, pull, retry or warm another model."""
    if not expected_digest:
        return
    endpoint = _endpoint(backend.endpoint)
    model = _tag(config.model)
    if (not _DIGEST.fullmatch(expected_digest)
            or config.runtime.strip().casefold() != "ollama"
            or endpoint is None or model is None
            or model.casefold().endswith((":cloud", "-cloud"))):
        raise RuntimeError("Local Ollama preload requires an installed chat model and SHA-256 manifest digest")
    try:
        # Keep all requests in the literal loopback origin, without ambient
        # proxy configuration or redirects. Do not fetch missing models.
        async with httpx.AsyncClient(timeout=60, trust_env=False, follow_redirects=False) as client:
            async with asyncio.timeout(3):
                inventory = await _bounded_json(client, "GET", endpoint)
            rows = inventory.get("models") if isinstance(inventory, dict) else None
            if not isinstance(rows, list) or len(rows) > 512:
                raise ValueError("invalid inventory")
            records = [
                record for record in rows
                if isinstance(record, dict)
                and model in (_tag(record.get("name")), _tag(record.get("model")))
            ]
            if len(records) != 1:
                raise ValueError("chat model must exist once")
            record = records[0]
            digest = record.get("digest")
            identity_fields = [record[k] for k in ("name", "model") if k in record]
            if (any(_tag(field) != model for field in identity_fields)
                    or not isinstance(digest, str)
                    or digest.removeprefix("sha256:") != expected_digest
                    or type(record.get("size")) is not int or record["size"] <= 0
                    or record.get("remote_host") or record.get("remote_model")):
                raise ValueError("model has no matching local identity")
            async with asyncio.timeout(60):
                loaded = await _bounded_json(
                    client, "POST", endpoint.removesuffix("/tags") + "/generate",
                    payload={"model": model, "stream": False, "keep_alive": "5m"},
                )
            if (not isinstance(loaded, dict) or loaded.get("done") is not True
                    or loaded.get("done_reason") != "load" or _tag(loaded.get("model")) != model
                    or loaded.get("response") not in (None, "")):
                raise ValueError("unexpected preload result")
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
        # Do not log paths, provider bodies or model contents on failure.
        raise RuntimeError("Configured local Ollama chat model could not be preloaded") from None

def preload_from_environment() -> None:
    """Optional preparation in the verified pair's child before its Core starts."""
    digest = os.getenv("AURA_LOCAL_CHAT_PRELOAD_SHA256", "").strip()
    if digest:
        asyncio.run(preload_local_chat_model(
            RuntimeConfig.from_environment(), BackendConfig.from_environment(), digest,
        ))
