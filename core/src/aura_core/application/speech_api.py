"""Local-only HTTP controls for the full-duplex speech session."""
from __future__ import annotations

import base64
import binascii
import os
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StrictBool

from aura_core.application.full_duplex_session import SpeechPreparationError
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


class AudioRequest(SessionRequest):
    audio_base64: str = Field(min_length=1, max_length=28_000_000)


class PCMChunkRequest(SessionRequest):
    pcm_base64: str = Field(default="", max_length=9000)
    end: bool = False


class SpeakRequest(SessionRequest):
    text: str = Field(min_length=1, max_length=8000)
    return_audio: StrictBool = False


class LatencySampleRequest(SessionRequest):
    stage: str = Field(pattern="^(llm_first_token|browser_first_audio|tts_browser_first_signal|end_to_end)$")
    milliseconds: float = Field(ge=0, le=600_000)


@router.post("/sessions")
async def start_session(
    body: SessionRequest,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    if not body.confirmed:
        raise HTTPException(status_code=409, detail="Explicit confirmation is required to activate microphone processing")
    config = getattr(request.app.state, "sherpa_onnx_config", None)
    if (config is not None and config.asr_profile != "sherpa-en"
            and (config.enabled or config.asr_profile == "nemotron-tr-experimental")
            and not config.health()["available"]):
        # Explicit non-default wake profiles must fail closed instead of
        # opening a wake-free legacy recorder/inference session.
        raise HTTPException(status_code=503, detail="Seçilen yerel uyandırma ve konuşma profili hazır değil.")
    try:
        snapshot = await _manager(request).start(body.session_id, disconnected=request.is_disconnected)
    except SpeechPreparationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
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
        transcript = await manager.ingest_audio(audio)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Invalid audio payload") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"session_id": body.session_id, "transcript": transcript, "state": manager.snapshot().state}


@router.post("/sessions/pcm")
async def ingest_pcm_chunk(
    body: PCMChunkRequest,
    request: Request,
    response: Response,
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
    response.headers["Cache-Control"] = "no-store"
    return {"session_id": body.session_id, **result}


@router.post("/sessions/speak")
async def speak(
    body: SpeakRequest,
    request: Request,
    response: Response,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    if body.return_audio:
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if not body.confirmed:
            raise HTTPException(status_code=409, detail="Sesli yanıt için açık onay gerekiyor.")
    manager = _manager(request)
    if manager.snapshot().session_id != body.session_id:
        raise HTTPException(status_code=404, detail="Speech session not found")
    if getattr(request.app.state, "tts_startup_available", None) is False:
        raise HTTPException(status_code=503, detail="Local TTS provider is unavailable")
    try:
        audio = await manager.speak(body.text, return_audio=body.return_audio)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="TTS execution was not authorized") from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Local TTS deadline exceeded") from exc
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail="Local TTS provider failed") from exc
    return {"session_id": body.session_id, "state": manager.snapshot().state,
            **({"audio": audio} if body.return_audio else {})}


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
