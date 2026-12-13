"""Opt-in local Turkish transcription of a short, explicitly selected PCM file."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hmac
import json
import os
import re
from pathlib import Path
import stat
from struct import unpack_from
from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse, Response

from aura_core.application.paired_device_voice import _local_file, _pairs
from aura_core.kernel.capabilities import CapabilityCategory, CapabilityDefinition, CapabilityRegistry, ProviderType
from aura_core.kernel.permissions import (
    AuthorizationDecision, AuthorizationLevel, AuthorizationRequest, PermissionEngine, PermissionPolicy, RiskLevel,
)
from aura_core.kernel.services import ServiceCategory, ServiceDefinition, ServiceRegistry

STATUS = "/api/device/voice/transcribe-status"
TRANSCRIBE = "/api/device/voice/transcribe"
MAX_AUDIO = 480044  # Canonical 44-byte WAV header + 15 seconds of mono PCM16.
MAX_TEXT = 4000
PRINCIPAL = "paired_device_transcription"
CAPABILITY = "speech.transcribe"
SCOPE = "paired_turkish_pcm_import"
BASE_FILES = {"model.bin", "config.json", "tokenizer.json"}
VOCABULARIES = {"vocabulary.txt", "vocabulary.json"}
TERMS_HEADER = "X-AURA-Whisper-Terms"
_TERM_WIRE = re.compile(r"(?:[0-9a-f]{2}){1,160}")
_TERM = re.compile(r"[A-Za-z0-9ÇĞİÖŞÜÂÎÛçğıöşüâîû]{1,24}(?:[ -][A-Za-z0-9ÇĞİÖŞÜÂÎÛçğıöşüâîû]{1,24})*")


def _terms(value: str) -> tuple[str, ...]:
    # The wire field is ASCII-only, and decode rejects a prompt or markup.
    if not _TERM_WIRE.fullmatch(value):
        raise ValueError("Invalid Whisper terms")
    values = tuple(bytes.fromhex(value).decode("utf-8").split(","))
    if (not 1 <= len(values) <= 3 or len(set(v.casefold() for v in values)) != len(values)
            or any(len(term) > 24 or not _TERM.fullmatch(term) for term in values)):
        raise ValueError("Invalid Whisper terms")
    return values


def _model_path(filename):
    doc = json.loads(_local_file(filename, 4096, private=True), object_pairs_hook=_pairs)
    if (not isinstance(doc, dict) or set(doc) != {"version", "model_dir", "sha256"}
            or type(doc["version"]) is not int or doc["version"] != 1
            or not isinstance(doc["model_dir"], str) or not isinstance(doc["sha256"], dict)):
        raise ValueError("Invalid Whisper configuration")
    pins = doc["sha256"]
    suffix = set(pins) - BASE_FILES
    if not BASE_FILES.issubset(pins) or len(suffix) != 1 or not suffix <= VOCABULARIES:
        raise ValueError("Invalid Whisper asset set")
    root = Path(doc["model_dir"])
    if not root.is_absolute() or root.resolve(strict=True) != root:
        raise ValueError("Expected fixed local Whisper directory")
    info = root.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) & 0o022 or {p.name for p in root.iterdir()} != set(pins)):
        raise ValueError("Unsafe Whisper model directory")
    for name, digest in pins.items():
        limit = (512 if name == "model.bin" else 16) * 1024 * 1024
        _local_file(str(root / name), limit, digest=digest)
    return str(root)


def _pcm(raw):
    # Reject all optional chunks, padding, alternate rates/codecs and trailing data.
    if not 46 <= len(raw) <= MAX_AUDIO or (len(raw) - 44) % 2:
        raise ValueError("Invalid PCM size")
    if (raw[:4] != b"RIFF" or raw[8:16] != b"WAVEfmt " or raw[36:40] != b"data"
            or unpack_from("<I", raw, 4)[0] != len(raw) - 8
            or unpack_from("<IHHIIHH", raw, 16) != (16, 1, 1, 16000, 32000, 2, 16)
            or unpack_from("<I", raw, 40)[0] != len(raw) - 44):
        raise ValueError("Expected canonical mono 16 kHz PCM16 WAV")
    return memoryview(raw)[44:]


class LocalWhisper:
    def __init__(self, filename):
        from faster_whisper import WhisperModel
        from faster_whisper.vad import get_vad_model

        self.model = WhisperModel(_model_path(filename), device="cpu", compute_type="int8",
                                  cpu_threads=2, num_workers=1, local_files_only=True)
        if not self.model.model.is_multilingual:
            raise ValueError("Expected local multilingual Whisper model")
        get_vad_model()

    def transcribe(self, audio, terms: tuple[str, ...] = ()):
        import numpy as np

        pcm = _pcm(audio)
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        segments, _ = self.model.transcribe(
            samples, language="tr", task="transcribe", beam_size=2, temperature=0.0, vad_filter=True,
            condition_on_previous_text=False, max_new_tokens=192,
            **({"hotwords": ", ".join(terms)} if terms else {}),
        )
        pieces = []
        size = 0
        for segment in segments:
            size += len(segment.text.encode("utf-8"))
            if size > MAX_TEXT:
                raise ValueError("Transcription too long")
            pieces.append(segment.text)
        return "".join(pieces).strip()


def _permissions():
    services = ServiceRegistry()
    capabilities = CapabilityRegistry(services)
    service = services.register(ServiceDefinition(name="paired-whisper-local", version="1.0.0",
                                                  provider="core", category=ServiceCategory.INFRASTRUCTURE), object())
    capabilities.register(CapabilityDefinition(
        capability_id=CAPABILITY, name="Paired Turkish PCM transcription", version="1.0.0",
        description="Fixed local Whisper transcription of one selected PCM", provider_id=service.service_id,
        provider_type=ProviderType.CORE, category=CapabilityCategory.VOICE, risk_level="low",
    ))
    engine = PermissionEngine(capabilities)
    engine.add_policy(PermissionPolicy(
        policy_id="paired-device:speech.transcribe", policy_version="1.0.0", principal_id=PRINCIPAL,
        capability_id=CAPABILITY, operation_id=CAPABILITY, resource_scope=SCOPE,
        authorization_level=AuthorizationLevel.EXECUTE, decision=AuthorizationDecision.ALLOW,
    ))
    return engine


def install(app, filename, token):
    base = app.router.lifespan_context
    adapter = None
    native = None

    @asynccontextmanager
    async def lifespan(app):
        nonlocal adapter
        async with base(app):
            try:
                async with asyncio.timeout(15):
                    adapter = await asyncio.to_thread(LocalWhisper, filename)
            except Exception:
                # A missing dependency or mismatched model never breaks text chat.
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
        headers = {"Cache-Control": "no-store"}
        if adapter is not None:
            headers[TERMS_HEADER] = "1"
        return JSONResponse({"available": adapter is not None}, headers=headers)

    @app.post(TRANSCRIBE, include_in_schema=False)
    async def transcribe(request: Request):
        nonlocal native
        if not authorized(request):
            return Response(status_code=401)
        if adapter is None:
            return Response(status_code=503)
        if (request.headers.getlist("Content-Type") != ["audio/wav"]
                or request.headers.getlist("Content-Encoding")):
            return Response(status_code=415)
        if native is not None and not native.done():
            return Response(status_code=429)
        try:
            wire = request.headers.getlist(TERMS_HEADER)
            if len(wire) > 1:
                return Response(status_code=422)
            terms = _terms(wire[0]) if wire else ()
            raw = bytearray()
            async with asyncio.timeout(4):
                async for chunk in request.stream():
                    if len(chunk) + len(raw) > MAX_AUDIO:
                        return Response(status_code=413)
                    raw.extend(chunk)
            _pcm(raw)
        except (ValueError, TimeoutError):
            return Response(status_code=422)
        if native is not None and not native.done():
            return Response(status_code=429)
        policy = _permissions()
        if policy.authorize(AuthorizationRequest(
            request_id=str(uuid4()), principal_id=PRINCIPAL, capability_id=CAPABILITY,
            operation_id=CAPABILITY, resource_scope=SCOPE, risk_level=RiskLevel.LOW,
        )).decision is not AuthorizationDecision.ALLOW:
            return Response(status_code=403)
        if adapter is None:
            return Response(status_code=503)
        task = asyncio.create_task(asyncio.to_thread(adapter.transcribe, raw, terms))
        native = task

        def release(finished):
            nonlocal native
            if native is finished:
                native = None
            if not finished.cancelled():
                finished.exception()

        # Native work holds the slot until actual completion, even after a
        # client timeout. Keep no completed task result in the service state.
        task.add_done_callback(release)
        try:
            text = await asyncio.wait_for(asyncio.shield(task), timeout=12)
        except Exception:
            return Response(status_code=503)
        headers = {"Cache-Control": "no-store"}
        if terms:
            headers[TERMS_HEADER] = "1"
        return JSONResponse({"text": text}, headers=headers)


def install_from_environment():
    from aura_core.main import app

    install(app, os.environ["AURA_PAIRED_DEVICE_WHISPER_CONFIG"],
            os.environ["AURA_DEVICE_CONVERSATION_TOKEN"])
