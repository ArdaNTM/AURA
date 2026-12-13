"""Private, explicitly configured Turkish speech for one paired gateway."""
from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
import hashlib
import hmac
import io
import json
import os
from pathlib import Path
import stat
import sys
import wave

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from mcp.client.stdio import StdioServerParameters

from aura_core.application.full_duplex_session import GatewaySpeechSynthesizer
from aura_core.kernel.capabilities import CapabilityCategory, CapabilityDefinition, CapabilityRegistry, LatencyClass, ProviderType, QualityClass
from aura_core.kernel.permissions import AuthorizationDecision, AuthorizationLevel, PermissionEngine, PermissionPolicy
from aura_core.kernel.services import ServiceCategory, ServiceDefinition, ServiceRegistry, ServiceState
from aura_core.mcp.connection import MCPConnection
from aura_core.mcp.gateway import MCPGateway
from aura_core.mcp.mcp_provider import MCPProvider
from aura_core.mcp.provider import ProviderDefinition, ProviderRegistry

MAX_TEXT = 800
MAX_AUDIO = 4 * 1024 * 1024
VOICE = "speech.synthesize"
SCOPE = "paired_turkish_audio"
PRINCIPAL = "paired_device_voice"
PROVIDER = "tts.paired-piper"
STATUS = "/api/device/voice/status"
SYNTH = "/api/device/voice/synthesize"


def _pairs(values):
    out = {}
    for key, value in values:
        if key in out:
            raise ValueError("Duplicate key")
        out[key] = value
    return out


def _local_file(path, limit, *, digest=None, private=False):
    if not isinstance(path, str):
        raise ValueError("Expected filename")
    file = Path(path)
    if not file.is_absolute() or file.resolve(strict=True) != file:
        raise ValueError("Expected absolute regular file")
    with os.fdopen(os.open(file, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        record = os.fstat(stream.fileno())
        mode = stat.S_IMODE(record.st_mode)
        if (not stat.S_ISREG(record.st_mode) or record.st_uid != os.getuid()
                or record.st_nlink != 1 or mode & 0o022 or (private and mode != 0o600)
                or not 1 <= record.st_size <= limit):
            raise ValueError("Invalid voice asset")
        if digest is None:
            contents = stream.read(limit + 1)
            if len(contents) != record.st_size:
                raise ValueError("Voice asset changed")
            return contents
        if (not isinstance(digest, str) or len(digest) != 64
                or not hmac.compare_digest(hashlib.file_digest(stream, "sha256").hexdigest(), digest)):
            raise ValueError("Voice asset digest mismatch")


def _assets(filename):
    doc = json.loads(_local_file(filename, 4096, private=True), object_pairs_hook=_pairs)
    if (not isinstance(doc, dict)
            or set(doc) != {"version", "model_path", "model_sha256", "config_path", "config_sha256"}
            or type(doc["version"]) is not int or doc["version"] != 1
            or not isinstance(doc["model_path"], str) or not doc["model_path"].endswith(".onnx")):
        raise ValueError("Invalid voice configuration")
    _local_file(doc["model_path"], 256 * 1024 * 1024, digest=doc["model_sha256"])
    _local_file(doc["config_path"], 128 * 1024, digest=doc["config_sha256"])
    return doc["model_path"], doc["config_path"]


def _validated_wav(result):
    payload = result  # MCPGateway unwraps successful structured content.
    if (not isinstance(payload, dict)
            or payload.get("mime_type") != "audio/wav" or payload.get("provider") != "piper"):
        raise ValueError("No verified Piper WAV")
    encoded = payload.get("audio_base64")
    if not isinstance(encoded, str) or not 1 <= len(encoded) <= (MAX_AUDIO + 2) // 3 * 4:
        raise ValueError("Invalid audio payload")
    audio = base64.b64decode(encoded, validate=True)
    if not 44 <= len(audio) <= MAX_AUDIO or int.from_bytes(audio[4:8], "little") + 8 != len(audio):
        raise ValueError("Invalid WAV size")
    with wave.open(io.BytesIO(audio), "rb") as wav:
        if (wav.getnchannels() != 1 or wav.getsampwidth() != 2 or not 8000 <= wav.getframerate() <= 48000
                or not 1 <= wav.getnframes() <= wav.getframerate() * 90
                or len(wav.readframes(wav.getnframes())) != wav.getnframes() * 2):
            raise ValueError("Invalid PCM format")
    return audio


@asynccontextmanager
async def _adapter(filename):
    model_path, config_path = _assets(filename)
    src = Path(__file__).resolve().parents[2]
    script = src.parent / "scripts" / "piper_tts_mcp.py"
    connection = MCPConnection(read_timeout_seconds=8)
    try:
        # Only this fixed, packaged stdio server is started; never inherit Core credentials.
        await connection.connect_stdio(StdioServerParameters(
            command=sys.executable,
            args=["-IB", "-c", "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));import onnxruntime;onnxruntime.disable_telemetry_events();runpy.run_path(sys.argv.pop(1),run_name='__main__')",
                  str(src), str(script), "--paired-low-latency"],
            env={"PATH": os.defpath, "LANG": "C.UTF-8", "HOME": os.environ["HOME"],
                 "AURA_PIPER_MODEL_PATH": model_path, "AURA_PIPER_CONFIG_PATH": config_path},
        ))
        provider = MCPProvider(connection)
        if {tool.name for tool in await provider.list_tools()} != {"synthesize"}:
            raise ValueError("Expected only the fixed synthesize tool")
        services = ServiceRegistry()
        providers = ProviderRegistry(services)
        capabilities = CapabilityRegistry(services)
        service = services.register(ServiceDefinition(name="paired-piper-local", version="1.0.0",
                                                       provider="mcp", category=ServiceCategory.MCP), object())
        providers.register(ProviderDefinition(provider_id=PROVIDER, name="paired-piper-local", version="1.0.0",
                                              service_id=service.service_id), provider)
        services.update_state(service.service_id, ServiceState.RUNNING)
        capabilities.register(CapabilityDefinition(
            capability_id=VOICE, name="Paired Turkish speech", version="1.0.0",
            description="Fixed operator-configured Turkish Piper", provider_id=PROVIDER, provider_type=ProviderType.MCP,
            category=CapabilityCategory.VOICE, priority=100, latency_class=LatencyClass.LOW,
            quality_class=QualityClass.HIGH, tool_name="synthesize", risk_level="low",
        ))
        async def synthesize(text):
            # A fresh engine per utterance bounds its in-memory audit history.
            permissions = PermissionEngine(capabilities)
            permissions.add_policy(PermissionPolicy(
                policy_id="paired-device:speech.synthesize", policy_version="1.0.0", principal_id=PRINCIPAL,
                capability_id=VOICE, operation_id=VOICE, resource_scope=SCOPE,
                authorization_level=AuthorizationLevel.EXECUTE, decision=AuthorizationDecision.ALLOW,
            ))
            voice = GatewaySpeechSynthesizer(gateway=MCPGateway(capabilities, providers, permissions),
                                            principal_id=PRINCIPAL, resource_scope=SCOPE)
            return await voice.synthesize(text, session_id=PRINCIPAL)

        yield synthesize
    finally:
        await connection.close()


def install(app, filename, token):
    """Attach the opt-in loopback endpoint to the isolated paired process only."""
    base = app.router.lifespan_context
    adapter = None
    gate = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app):
        nonlocal adapter
        from contextlib import AsyncExitStack
        async with base(app), AsyncExitStack() as stack:
            try:
                async with asyncio.timeout(18):
                    adapter = await stack.enter_async_context(_adapter(filename))
            except Exception:
                # The explicit device voice option does not disable text chat.
                adapter = None
            try:
                yield
            finally:
                adapter = None

    app.router.lifespan_context = lifespan

    def authorized(request):
        key = request.headers.getlist("X-AURA-Conversation-Token")
        return (request.client is not None and request.client.host == "127.0.0.1"
                and len(key) == 1 and key[0].isascii() and hmac.compare_digest(key[0], token))

    @app.get(STATUS, include_in_schema=False)
    async def status(request: Request):
        if not authorized(request):
            return Response(status_code=401)
        return JSONResponse({"available": adapter is not None})

    @app.post(SYNTH, include_in_schema=False)
    async def synthesize(request: Request):
        if not authorized(request):
            return Response(status_code=401)
        if adapter is None:
            return Response(status_code=503)
        try:
            if request.headers.getlist("Content-Type") != ["application/json"]:
                raise ValueError("Invalid media")
            data = bytearray()
            async with asyncio.timeout(2):
                async for chunk in request.stream():
                    data.extend(chunk)
                    if len(data) > 4096:
                        raise ValueError("Invalid voice request size")
            payload = json.loads(data, object_pairs_hook=_pairs)
            if not isinstance(payload, dict) or set(payload) != {"text"}:
                raise ValueError("Invalid voice request")
            text = payload["text"]
            if not isinstance(text, str) or not 1 <= len(text.strip().encode("utf-8")) <= MAX_TEXT:
                raise ValueError("Invalid voice text")
        except (ValueError, TimeoutError, RecursionError):
            return Response(status_code=422)
        if gate.locked():
            return Response(status_code=429)
        async with gate:
            try:
                async with asyncio.timeout(9):
                    result = await adapter(text)
                    audio = _validated_wav(result)
            except Exception:
                return Response(status_code=503)
            return Response(audio, media_type="audio/wav", headers={"Cache-Control": "no-store"})


def install_from_environment():
    from aura_core.main import app
    install(app, os.environ["AURA_PAIRED_DEVICE_PIPER_CONFIG"],
            os.environ["AURA_DEVICE_CONVERSATION_TOKEN"])
