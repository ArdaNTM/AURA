"""Local-only HTTP controls for the full-duplex speech session."""
from __future__ import annotations

import base64
import binascii
import os
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from uuid import UUID

from aura_core.security.http_auth import authenticated_principal
from aura_core.tts.offline_voice import OfflineVoiceConfig


router = APIRouter(prefix="/api/speech", tags=["full-duplex-speech"])


def _require_local(request: Request) -> None:
    client = request.client
    host = client.host if client is not None else ""
    if host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(status_code=403, detail="Local client required")


def _manager(request: Request):
    manager = getattr(request.app.state, "speech_session_manager", None)
    if manager is None:
        raise HTTPException(status_code=503, detail="Speech providers are not ready")
    request.app.state.last_user_activity = time.monotonic()
    return manager


class SessionRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    confirmed: bool = False


class StartSessionRequest(SessionRequest):
    wake_confirmed: bool = False


class AudioRequest(SessionRequest):
    audio_base64: str = Field(min_length=1, max_length=28_000_000)


class PCMChunkRequest(SessionRequest):
    pcm_base64: str = Field(default="", max_length=9000)
    end: bool = False


class SpeakRequest(SessionRequest):
    text: str = Field(min_length=1, max_length=8000)
    playback_id: UUID | None = None


class LatencySampleRequest(SessionRequest):
    stage: str = Field(pattern="^(llm_first_token|browser_first_audio|end_to_end)$")
    milliseconds: float = Field(ge=0, le=600_000)


@router.post("/sessions")
async def start_session(
    body: StartSessionRequest,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    if not body.confirmed:
        raise HTTPException(status_code=409, detail="Explicit confirmation is required to activate microphone processing")
    try:
        manager = _manager(request)
        snapshot = await (manager.start(body.session_id, wake_confirmed=True)
                          if body.wake_confirmed else manager.start(body.session_id))
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"session_id": snapshot.session_id, "state": snapshot.state}


@router.post("/sessions/audio")
async def ingest_audio(
    body: AudioRequest,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    manager = _manager(request)
    if manager.snapshot().session_id != body.session_id:
        raise HTTPException(status_code=404, detail="Speech session not found")
    try:
        audio = base64.b64decode(body.audio_base64, validate=True)
        if hasattr(manager, "ingest_audio_result"):
            transcript, wake_detected, wake_waiting = await manager.ingest_audio_result(audio)
        else:
            transcript, wake_detected, wake_waiting = await manager.ingest_audio(audio), False, False
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid audio payload") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    result = {"session_id": body.session_id, "transcript": transcript, "state": manager.snapshot().state}
    if wake_detected or wake_waiting:
        result.update(wake_detected=wake_detected, wake_waiting=wake_waiting)
    return result


@router.post("/sessions/pcm")
async def ingest_pcm_chunk(
    body: PCMChunkRequest,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    manager = _manager(request)
    if manager.snapshot().session_id != body.session_id:
        raise HTTPException(status_code=404, detail="Speech session not found")
    try:
        payload = base64.b64decode(body.pcm_base64, validate=True)
        result = await manager.ingest_pcm(payload, end=body.end)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(status_code=422, detail="Invalid PCM payload") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"session_id": body.session_id, **result}


@router.post("/sessions/speak")
async def speak(
    body: SpeakRequest,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    manager = _manager(request)
    if manager.snapshot().session_id != body.session_id:
        raise HTTPException(status_code=404, detail="Speech session not found")
    if getattr(request.app.state, "tts_startup_available", None) is False:
        raise HTTPException(status_code=503, detail="Local TTS provider is unavailable")
    try:
        if body.playback_id is None:
            await manager.speak(body.text)
        else:
            await manager.speak(body.text, playback_id=str(body.playback_id))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="TTS execution was not authorized") from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Local TTS deadline exceeded") from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail="Local TTS provider failed") from exc
    return {"session_id": body.session_id, "state": manager.snapshot().state}


@router.post("/sessions/interrupt")
async def interrupt(
    body: SessionRequest,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    manager = _manager(request)
    if manager.snapshot().session_id != body.session_id:
        raise HTTPException(status_code=404, detail="Speech session not found")
    await manager.interrupt(reason="api_interrupt", keep_listening=True)
    return {"session_id": body.session_id, "state": manager.snapshot().state}


@router.get("/health")
async def voice_health(request: Request) -> dict[str, object]:
    _require_local(request)
    config = getattr(request.app.state, "sherpa_onnx_config", None)
    sherpa = config.health() if config is not None else {"enabled": False, "available": False, "reason": "not_composed"}
    manager = getattr(request.app.state, "speech_session_manager", None)
    provider = os.getenv("AURA_TTS_PROVIDER", "kokoro").strip().casefold()
    if provider not in {"piper", "kokoro"}:
        provider = None
    tts_available = getattr(request.app.state, "tts_startup_available", None)
    # This is configuration evidence only; do not launch synthesis or alter
    # Core composition just to report it. Never return config paths or errors.
    try:
        turkish_config_validated = provider == "piper" and OfflineVoiceConfig.from_environment() is not None
    except (OSError, ValueError, RuntimeError):
        turkish_config_validated = False
    return {"full_duplex_available": manager is not None, "sherpa_onnx": sherpa,
            "tts_available": tts_available,
            "tts_readiness": {"provider": provider, "registered": tts_available is True,
                              "turkish_config_validated": turkish_config_validated},
            "kokoro_language": "en-us", "kokoro_runtime": "kokoro-onnx" if
            __import__("os").getenv("AURA_KOKORO_ONNX_ENABLED", "0") == "1" else "kokoro-python",
            "latency": manager.latency_snapshot() if manager is not None else {}}


@router.post("/sessions/latency")
async def record_latency(
    body: LatencySampleRequest, request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    manager = _manager(request)
    if manager.snapshot().session_id != body.session_id:
        raise HTTPException(status_code=404, detail="Speech session not found")
    manager.record_client_latency(body.stage, body.milliseconds)
    return {"accepted": True, "latency": manager.latency_snapshot()}


@router.delete("/sessions/{session_id}")
async def close_session(
    session_id: str,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    manager = _manager(request)
    if manager.snapshot().session_id != session_id:
        raise HTTPException(status_code=404, detail="Speech session not found")
    await manager.close()
    return {"session_id": session_id, "state": "idle"}
