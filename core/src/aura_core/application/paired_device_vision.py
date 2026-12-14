"""One explicitly submitted product photo; isolated paired Core process only."""
from __future__ import annotations

import asyncio
import hmac
import json
import os
import struct
import unicodedata
from pathlib import Path

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response

from aura_core.application.paired_device_voice import _local_file, _pairs
from aura_core.application.product_frame import PRODUCT_FRAME_OBSERVATION_PROMPT
from aura_core.config.backend import BackendConfig
from aura_core.kernel.capabilities import CapabilityRegistry
from aura_core.kernel.permissions import (
    AuthorizationDecision, AuthorizationLevel, PermissionEngine, PermissionPolicy,
)
from aura_core.kernel.services import ServiceRegistry
from aura_core.mcp.gateway import MCPGateway
from aura_core.mcp.provider import ProviderRegistry
from aura_core.providers.ollama_vision_mcp import (
    PRODUCT_DETECTOR_PROVIDER, GovernedImageUnderstanding, ImageUnderstandingDenied, ImageUnderstandingUnavailable,
    register_local_ollama_vision,
)

from aura_core.providers.product_detector_mcp import register_product_detector

STATUS = "/api/device/vision/status"
VISION = "/api/device/vision"
MAX_IMAGE = 2 * 1024 * 1024
PRINCIPAL = "paired_device_product_vision"
CAPABILITY = "vision.image.describe"
SCOPE = "vision/consented/image"
_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _image(raw):
    # The paired HTTPS gateway verifies the raster and rebuilds PNG framing.
    # This second boundary checks the fixed wire format, not a general decoder.
    if (not 57 <= len(raw) <= MAX_IMAGE
            or not raw.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            or not raw.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82")):
        raise ValueError("Expected bounded canonical PNG")
    width, height, depth, color, compression, filtering, interlace = struct.unpack_from(">IIBBBBB", raw, 16)
    if (not 1 <= width <= 1024 or not 1 <= height <= 1024
            or depth != 8 or color not in (2, 6) or any((compression, filtering, interlace))):
        raise ValueError("Expected bounded RGB/RGBA PNG")


def _description(text):
    doc = json.loads(text, object_pairs_hook=_pairs)
    if doc == {"status": "no_product"}:
        return "Tanımlanabilir ürün yok."
    if (not isinstance(doc, dict) or set(doc) != {"status", "description"}
            or doc["status"] not in ("observed", "uncertain") or not isinstance(doc["description"], str)):
        raise ValueError("Invalid product observation")
    result = doc["description"].strip()
    if (not 1 <= len(result.encode("utf-8")) <= 1200
            or any(unicodedata.category(char).startswith("C") for char in result)):
        raise ValueError("Invalid bounded description")
    return ("Nesnenin türü kesin değil. " if doc["status"] == "uncertain" else "") + result


def _provider(filename, endpoint):
    config = json.loads(_local_file(filename, 4096, private=True), object_pairs_hook=_pairs)
    if not isinstance(config, dict) or type(config.get("version")) is not int:
        raise ValueError("Invalid paired vision configuration")
    services = ServiceRegistry()
    capabilities = CapabilityRegistry(services)
    providers = ProviderRegistry(services)
    if (config["version"] in (2, 3) and set(config) == {"version", "model_path", "model_sha256"}
            and isinstance(config["model_path"], str) and isinstance(config["model_sha256"], str)):
        if config["version"] == 2:
            from aura_core.application.device_product_detector import DeviceProductDetector as detector
        else:
            from aura_core.application.device_product_detector import DeviceProductDetectorYoloX as detector

        provider = register_product_detector(services, providers, capabilities, detector(
            Path(config["model_path"]), config["model_sha256"],
        ))
        return provider, providers, capabilities, PRODUCT_DETECTOR_PROVIDER
    if (config["version"] == 1 and set(config) == {"version", "model", "manifest_sha256"}
            and isinstance(config["model"], str) and isinstance(config["manifest_sha256"], str)):
        provider = register_local_ollama_vision(
            services=services, providers=providers, capabilities=capabilities,
            model=config["model"], base_url=endpoint, timeout=105,
            manifest_sha256=config["manifest_sha256"],
        )
        return provider, providers, capabilities, None
    raise ValueError("Invalid paired vision configuration")


def _scoped_reader(providers, capabilities, provider_id=None):
    # One per request, so authorization telemetry stays bounded and private.
    engine = PermissionEngine(capabilities)
    engine.add_policy(PermissionPolicy(
        policy_id="paired-device:vision.product.describe", policy_version="1.0.0",
        principal_id=PRINCIPAL, capability_id=CAPABILITY, operation_id=CAPABILITY, resource_scope=SCOPE,
        authorization_level=AuthorizationLevel.READ, decision=AuthorizationDecision.ALLOW,
    ))
    gateway = MCPGateway(capabilities, providers, engine)
    if provider_id is None:
        return GovernedImageUnderstanding(gateway, authenticated_principal_id=PRINCIPAL)
    return GovernedImageUnderstanding(gateway, authenticated_principal_id=PRINCIPAL,
                                      expected_provider_id=provider_id)


async def _body(request, limit):
    body = bytearray()
    async with asyncio.timeout(3):
        async for part in request.stream():
            if len(body) + len(part) > limit:
                return None
            body.extend(part)
    return bytes(body)


def install(app, filename, token, endpoint):
    """Attach no public route on plain Core; only paired startup can opt in."""
    try:
        model = _provider(filename, endpoint)
    except (OSError, ValueError, RuntimeError, ImportError):
        model = None  # Text chat and other capabilities remain independent.
    busy = asyncio.Lock()

    def authorized(request):
        keys = request.headers.getlist("X-AURA-Conversation-Token")
        return (request.client is not None and request.client.host == "127.0.0.1"
                and len(keys) == 1 and keys[0].isascii() and hmac.compare_digest(keys[0], token))

    @app.post(STATUS, include_in_schema=False)
    async def status(request: Request):
        if not authorized(request):
            return Response(status_code=401, headers=_HEADERS)
        if (request.headers.getlist("Content-Type") != ["application/json"]
                or request.headers.getlist("Content-Encoding")):
            return Response(status_code=415, headers=_HEADERS)
        try:
            if await _body(request, 2) != b"{}":
                return Response(status_code=422, headers=_HEADERS)
        except TimeoutError:
            return Response(status_code=422, headers=_HEADERS)
        if model is not None:
            try:
                await model[0].verify_installed()
                return JSONResponse({"available": True}, headers=_HEADERS)
            except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
                pass
        return JSONResponse({"available": False}, headers=_HEADERS)

    @app.post(VISION, include_in_schema=False)
    async def describe(request: Request):
        if not authorized(request):
            return Response(status_code=401, headers=_HEADERS)
        if model is None:
            return Response(status_code=503, headers=_HEADERS)
        if request.headers.getlist("Content-Type") != ["image/png"] or request.headers.getlist("Content-Encoding"):
            return Response(status_code=415, headers=_HEADERS)
        if busy.locked():
            return Response(status_code=429, headers=_HEADERS)
        async with busy:
            try:
                image = await _body(request, MAX_IMAGE)
                if image is None:
                    return Response(status_code=413, headers=_HEADERS)
                _image(image)
            except (ValueError, TimeoutError):
                return Response(status_code=422, headers=_HEADERS)
            try:
                proof = await _scoped_reader(*model[1:]).describe(
                    image, prompt=PRODUCT_FRAME_OBSERVATION_PROMPT, capture_confirmed=True,
                )
                description = _description(proof.description)
            except ImageUnderstandingDenied:
                return Response(status_code=403, headers=_HEADERS)
            except (ImageUnderstandingUnavailable, ValueError, RecursionError):
                return Response(status_code=503, headers=_HEADERS)
            return JSONResponse({"description": description}, headers=_HEADERS)


def install_from_environment():
    from aura_core.main import app

    install(app, os.environ["AURA_PAIRED_DEVICE_VISION_CONFIG"],
            os.environ["AURA_DEVICE_CONVERSATION_TOKEN"], BackendConfig.from_environment().endpoint)
