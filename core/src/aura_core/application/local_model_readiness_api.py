"""Opt-in metadata-only readiness for the explicitly configured local Ollama."""
from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
import httpx

from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig
from aura_core.runtime.adapter import normalize_ollama_model
from aura_core.security.http_auth import authenticated_principal

router = APIRouter(tags=["local-model-readiness"])
_MAX_BYTES = 256 * 1024
_MAX_MODELS = 512
_ROLES = ("chat", "code", "vision")
_MODEL = re.compile(r"[a-z0-9][a-z0-9_.-]{0,95}(?::[a-z0-9][a-z0-9_.-]{0,95})?", re.IGNORECASE | re.ASCII)


def _endpoint(raw: str) -> str | None:
    try:
        parts = urlsplit(raw)
        host = parts.hostname
        port = parts.port
        if (parts.scheme != "http" or parts.username is not None or parts.password is not None
                or host not in ("127.0.0.1", "::1", "localhost") or not port
                or parts.path not in ("", "/") or parts.query or parts.fragment):
            return None
    except (TypeError, ValueError):
        return None
    # Reconstruct a literal loopback URL rather than resolving even localhost.
    return f"http://{'[::1]' if host == '::1' else '127.0.0.1'}:{port}/api/tags"


def _tag(raw: object) -> str | None:
    if not isinstance(raw, str) or len(raw) > 200:
        return None
    try:
        clean = normalize_ollama_model(raw)
    except ValueError:
        return None
    if not _MODEL.fullmatch(clean):
        return None
    return clean if ":" in clean else clean + ":latest"


async def _bounded_json(client, method: str, endpoint: str, *, payload=None):
    data = bytearray()
    headers = {"Accept": "application/json", "Accept-Encoding": "identity"}
    async with client.stream(method, endpoint, headers=headers, json=payload) as response:
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise ValueError("unexpected content encoding")
        async for part in response.aiter_bytes():
            if len(data) + len(part) > _MAX_BYTES:
                raise ValueError("local model response too large")
            data.extend(part)
    return json.loads(data)


async def _tags(endpoint: str) -> set[str]:
    async with asyncio.timeout(3):
        async with httpx.AsyncClient(timeout=2, trust_env=False, follow_redirects=False) as client:
            payload = await _bounded_json(client, "GET", endpoint)
    if not isinstance(payload, dict) or not isinstance(payload.get("models"), list) or len(payload["models"]) > _MAX_MODELS:
        raise ValueError("invalid inventory")
    names = set()
    for entry in payload["models"]:
        if not isinstance(entry, dict):
            raise ValueError("invalid inventory entry")
        name, model = entry.get("name"), entry.get("model")
        if not isinstance(name or model, str):
            raise ValueError("invalid inventory name")
        if isinstance(name, str) and isinstance(model, str) and name != model:
            raise ValueError("ambiguous inventory name")
        candidate = _tag(name or model)
        if candidate is not None:
            names.add(candidate)
    return names


def readiness_binding(config: RuntimeConfig, backend: BackendConfig, code: str, vision: str):
    """Fixed server-owned role candidates; no input from a browser request."""
    endpoint = _endpoint(backend.endpoint) if config.runtime.strip().casefold() == "ollama" else None
    return (endpoint, (_tag(config.model), _tag(code), _tag(vision)))


@router.get("/api/runtime/local-model-readiness")
async def local_model_readiness(
    request: Request,
    response: Response,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    if principal_id != "local_owner" or not request.client or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "Local Owner required")
    response.headers["Cache-Control"] = "no-store"
    endpoint, configured = getattr(request.app.state, "local_model_readiness", (None, (None, None, None)))
    if endpoint is None:
        return {"status": "disabled", "roles": {role: "unchecked" for role in _ROLES}}
    try:
        available = await _tags(endpoint)
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
        return {"status": "unavailable", "roles": {role: "unchecked" for role in _ROLES}}
    return {
        "status": "checked",
        "roles": {
            role: "unconfigured" if tag is None else "installed" if tag in available else "missing"
            for role, tag in zip(_ROLES, configured, strict=True)
        },
    }
