"""Explicit startup-only warm-up for a digest-pinned, installed Ollama chat model."""
from __future__ import annotations

import asyncio
import os
import re
import threading

import httpx

from aura_core.application.local_model_readiness_api import _bounded_json, _endpoint, _tag
from aura_core.application.owner_chat_prompt import public_default_owner_chat_system_prefix
from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig

_DIGEST = re.compile(r"[a-f0-9]{64}", flags=re.ASCII)
_PREFIX_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
_PREFIX_DIGEST = "0edcdef34593eac1aa2be9c7d06c432dcf81945adca5eca2f27662c18f168ba0"
_PREFIX_PROBE = "Bağlantı hazır mı?"
_START_LOCK = threading.Lock()
_STARTED = False


async def preload_local_chat_model(
    config: RuntimeConfig, backend: BackendConfig, expected_digest: str, *, prefix_prefill: bool = False,
    require_resident: bool = False,
) -> None:
    """Load before ready; only the separately opted-in public prefix can generate."""
    if prefix_prefill and (config.model != _PREFIX_MODEL or expected_digest != _PREFIX_DIGEST):
        raise RuntimeError("Owner prompt prefill requires the supported local public model and pinned manifest")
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
                    or loaded.get("response") not in (None, "")
                    or any(loaded.get(k) for k in ("remote_host", "remote_model", "error"))):
                raise ValueError("unexpected preload result")
            if require_resident:
                async with asyncio.timeout(3):
                    running = await _bounded_json(client, "GET", endpoint.removesuffix("/tags") + "/ps")
                rows = running.get("models") if isinstance(running, dict) else None
                if not isinstance(rows, list) or len(rows) > 512:
                    raise ValueError("invalid active models")
                resident = [
                    row for row in rows
                    if isinstance(row, dict) and model in (_tag(row.get("name")), _tag(row.get("model")))
                ]
                if len(resident) != 1:
                    raise ValueError("model not uniquely resident")
                record = resident[0]
                active_digest = record.get("digest")
                if (any(_tag(record[k]) != model for k in ("name", "model") if k in record)
                        or not isinstance(active_digest, str)
                        or active_digest.removeprefix("sha256:") != expected_digest
                        or any(record.get(k) for k in ("remote_host", "remote_model"))):
                    raise ValueError("resident model identity changed")
            if prefix_prefill:
                async with asyncio.timeout(25):
                    response = await _bounded_json(
                        client, "POST", endpoint.removesuffix("/tags") + "/chat",
                        payload={
                            "model": model, "stream": False, "think": False, "keep_alive": "5m",
                            "options": {"num_predict": 1, "temperature": 0.0},
                            "messages": [
                                {"role": "system", "content": public_default_owner_chat_system_prefix()},
                                {"role": "user", "content": _PREFIX_PROBE},
                            ],
                        },
                    )
                if (not isinstance(response, dict) or response.get("done") is not True
                        or _tag(response.get("model")) != model
                        or any(response.get(key) for key in ("remote_host", "remote_model", "error"))
                        or response.get("done_reason") not in ("stop", "length")
                        or type(response.get("eval_count")) is not int
                        or response["eval_count"] != 1):
                    raise ValueError("unexpected bounded prefill result")
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
        # Do not log paths, provider bodies or model contents on failure.
        raise RuntimeError("Configured local Ollama chat model could not be preloaded") from None

def preload_device_voice_from_environment() -> None:
    """Load only the operator-pinned voice model before the paired runtime starts."""
    if (os.getenv("AURA_LOCAL_CHAT_PRELOAD_SHA256")
            or os.getenv("AURA_LOCAL_OWNER_PREFIX_PREFILL", "0") == "1"):
        raise RuntimeError("Device voice warm-up cannot be combined with text model warm-up")
    model = os.getenv("AURA_DEVICE_VOICE_MODEL", "")
    digest = os.getenv("AURA_DEVICE_VOICE_MODEL_SHA256", "")
    base = RuntimeConfig.from_environment()
    if not model or not digest or model.casefold() == base.model.casefold():
        raise RuntimeError("Device voice warm-up requires a distinct local model and its manifest digest")
    asyncio.run(preload_local_chat_model(
        RuntimeConfig(runtime=base.runtime, model=model), BackendConfig.from_environment(),
        digest, require_resident=True,
    ))


def preload_from_environment() -> None:
    """Optional preparation in the verified pair's child before its Core starts."""
    global _STARTED
    digest = os.getenv("AURA_LOCAL_CHAT_PRELOAD_SHA256", "").strip()
    prefill = os.getenv("AURA_LOCAL_OWNER_PREFIX_PREFILL", "0") == "1"
    if not (digest or prefill):
        return
    if prefill:
        with _START_LOCK:
            if _STARTED:
                raise RuntimeError("Local model preparation was already attempted this startup")
            _STARTED = True
    asyncio.run(preload_local_chat_model(
        RuntimeConfig.from_environment(), BackendConfig.from_environment(), digest,
        prefix_prefill=prefill,
    ))


if __name__ == "__main__":
    preload_from_environment()
