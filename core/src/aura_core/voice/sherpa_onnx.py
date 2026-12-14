"""Local sherpa-onnx KWS with English streaming or opt-in Turkish final ASR.

Only owner-provisioned models are accepted. Input is float32 mono PCM at
16kHz, in bounded 100ms chunks. KWS never feeds its wake audio back into ASR.
No remote calls or automatic model downloads occur in the provider.
"""
from __future__ import annotations

import asyncio
import importlib.util
from importlib.metadata import PackageNotFoundError, version
import hashlib
import re
import io
import os
import time
import wave
import numpy as np
from dataclasses import dataclass
from pathlib import Path


_ONLINE_TR = "nemotron-tr-experimental"
_ONLINE_ASSETS = ("tokens", "encoder", "decoder", "joiner")

_WAKE_LABEL = "HEY_AURA"
_MAX_COMMAND_SAMPLES = 16000 * 10


def _path(key: str) -> Path | None:
    value = os.getenv(key, "").strip()
    return Path(value).expanduser() if value else None


@dataclass(frozen=True, slots=True)
class SherpaOnnxConfig:
    enabled: bool
    license_accepted: bool
    kws_tokens_path: Path | None
    kws_encoder_path: Path | None
    kws_decoder_path: Path | None
    kws_joiner_path: Path | None
    kws_keywords_path: Path | None
    asr_tokens_path: Path | None
    asr_encoder_path: Path | None
    asr_decoder_path: Path | None
    asr_joiner_path: Path | None
    asr_profile: str = "sherpa-en"
    whisper_model_path: Path | None = None

    online_tr_opt_in: bool = False
    online_tr_sha256: tuple[str, ...] = ()

    @classmethod
    def from_env(cls) -> "SherpaOnnxConfig":
        return cls(
            enabled=os.getenv("AURA_NIRVANA_VOICE_ENABLED", "0").strip().lower() in {"1", "true", "yes"},
            license_accepted=os.getenv("AURA_SHERPA_MODEL_LICENSE_ACCEPTED", "0") == "1",
            kws_tokens_path=_path("AURA_SHERPA_KWS_TOKENS_PATH"),
            kws_encoder_path=_path("AURA_SHERPA_KWS_ENCODER_PATH"),
            kws_decoder_path=_path("AURA_SHERPA_KWS_DECODER_PATH"),
            kws_joiner_path=_path("AURA_SHERPA_KWS_JOINER_PATH"),
            kws_keywords_path=_path("AURA_SHERPA_KWS_KEYWORDS_PATH"),
            asr_tokens_path=_path("AURA_SHERPA_ASR_TOKENS_PATH"),
            asr_encoder_path=_path("AURA_SHERPA_ASR_ENCODER_PATH"),
            asr_decoder_path=_path("AURA_SHERPA_ASR_DECODER_PATH"),
            asr_joiner_path=_path("AURA_SHERPA_ASR_JOINER_PATH"),
            asr_profile=os.getenv("AURA_NIRVANA_ASR", "sherpa-en").strip(),
            whisper_model_path=_path("AURA_NIRVANA_WHISPER_MODEL_PATH"),
            online_tr_opt_in=os.getenv("AURA_NIRVANA_EXPERIMENTAL_TR_STREAMING", "0") == "1",
            online_tr_sha256=tuple(os.getenv(f"AURA_SHERPA_ASR_{name.upper()}_SHA256", "")
                                   for name in _ONLINE_ASSETS),
        )

    def health(self) -> dict[str, object]:
        turkish = self.asr_profile == "whisper-tr"
        online_tr = self.asr_profile == _ONLINE_TR
        keys = ("kws_tokens", "kws_encoder", "kws_decoder", "kws_joiner", "kws_keywords")
        if not turkish:
            keys += ("asr_tokens", "asr_encoder", "asr_decoder", "asr_joiner")
        missing = [key for key in keys
                   if (path := getattr(self, key + "_path")) is None or not path.is_file()]
        if turkish:
            model = self.whisper_model_path
            if model is None or not model.is_absolute() or not all(
                (model / name).is_file() for name in ("config.json", "model.bin", "tokenizer.json")
            ):
                missing.append("whisper_local_model")
        package = importlib.util.find_spec("sherpa_onnx") is not None
        whisper_package = not turkish or all(
            importlib.util.find_spec(name) is not None
            for name in ("faster_whisper", "av", "ctranslate2")
        )
        same = (not turkish and self.kws_encoder_path is not None and
                self.kws_encoder_path == self.asr_encoder_path)
        if not self.enabled:
            reason = "disabled_by_feature_flag"
        elif not self.license_accepted:
            reason = "model_license_not_acknowledged"
        elif self.asr_profile not in {"sherpa-en", "whisper-tr", _ONLINE_TR}:
            reason = "unknown_asr_profile"
        elif online_tr and not self.online_tr_opt_in:
            reason = "experimental_profile_requires_opt_in"
        elif online_tr and not _exact_native_dependencies():
            reason = "experimental_profile_requires_exact_dependencies"
        elif online_tr and (len(self.online_tr_sha256) != len(_ONLINE_ASSETS)
                            or any(not re.fullmatch(r"[a-f0-9]{64}", digest) for digest in self.online_tr_sha256)):
            reason = "experimental_profile_requires_model_pins"
        elif not package or not whisper_package:
            reason = "python_package_unavailable"
        elif missing:
            reason = "model_files_unavailable"
        elif same:
            reason = "kws_and_asr_models_must_be_separate"
        else:
            reason = "ready"
        return {"provider": "sherpa-onnx", "enabled": self.enabled, "available": reason == "ready",
                "reason": reason, "missing": missing, "license_acknowledged": self.license_accepted,
                "kws_language": "en", "asr_language": "tr" if turkish or online_tr else "en",
                "asr_profile": self.asr_profile if self.asr_profile in {"sherpa-en", "whisper-tr", _ONLINE_TR} else "invalid",
                "asr_mode": "utterance_final" if turkish else "streaming", "sample_rate": 16000,
                "pcm_chunk_ms": 100, "wake_phrase": "Hey AURA"}


def _exact_native_dependencies() -> bool:
    try:
        return all(version(package) == "2.0.4" for package in ("sherpa-onnx", "sherpa-onnx-core"))
    except PackageNotFoundError:
        return False


def _verify_online_tr_assets(config: SherpaOnnxConfig) -> None:
    for name, digest in zip(_ONLINE_ASSETS, config.online_tr_sha256, strict=True):
        local = getattr(config, f"asr_{name}_path")
        if (local is None or not local.is_absolute() or local.is_symlink() or not local.is_file()
                or not 0 < local.stat().st_size <= 1024**3):
            raise ValueError("Invalid local streaming model asset")
        with local.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != digest:
                raise ValueError("Streaming model digest mismatch")


def _new_keyword_spotter(config: SherpaOnnxConfig):
    """Use exactly the same acoustic profile in live and offline review."""
    import sherpa_onnx

    return sherpa_onnx.KeywordSpotter(
        tokens=str(config.kws_tokens_path), encoder=str(config.kws_encoder_path),
        decoder=str(config.kws_decoder_path), joiner=str(config.kws_joiner_path),
        keywords_file=str(config.kws_keywords_path), num_threads=1,
        sample_rate=16000, feature_dim=80, provider="cpu",
    )


def _feed_wake_chunk(kws, stream, samples: np.ndarray) -> bool:
    if samples.size:
        stream.accept_waveform(16000, samples)
    while kws.is_ready(stream):
        kws.decode_stream(stream)
    return kws.get_result(stream) == _WAKE_LABEL


class SherpaOnnxRecognizer:
    def __init__(self, config: SherpaOnnxConfig) -> None:
        health = config.health()
        if not health["available"]:
            raise RuntimeError("sherpa-onnx unavailable: " + str(health["reason"]))
        self._config = config
        self._lock = asyncio.Lock()
        self._kws = None
        self._asr = None
        self._whisper = None
        self._sessions: dict[str, dict] = {}

    def _load(self) -> None:
        import sherpa_onnx
        c = self._config
        if c.asr_profile == _ONLINE_TR:
            if not c.health()["available"]:
                raise ValueError("Experimental streaming profile is not ready")
            _verify_online_tr_assets(c)
        kws = _new_keyword_spotter(c)
        if c.asr_profile == "whisper-tr":
            from aura_core.application.full_duplex_session import FasterWhisperRecognizer

            self._whisper = FasterWhisperRecognizer(
                model_size=str(c.whisper_model_path),
                device=os.getenv("AURA_STT_DEVICE", "auto"),
                compute_type=os.getenv("AURA_STT_COMPUTE_TYPE", "auto"),
                require_multilingual=True,
            )
            self._kws = kws
            return
        self._asr = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(c.asr_tokens_path), encoder=str(c.asr_encoder_path),
            decoder=str(c.asr_decoder_path), joiner=str(c.asr_joiner_path),
            num_threads=1, sample_rate=16000, feature_dim=80,
            decoding_method="greedy_search", provider="cpu",
            **({"enable_endpoint_detection": False} if c.asr_profile == _ONLINE_TR else {}),
        )

        self._kws = kws

    def _prepare_turkish(self) -> bool:
        if self._kws is None:
            self._load()
        if self._whisper is not None:
            self._whisper.prepare_offline()
        return True

    async def prepare_session(self) -> bool:
        """Only the opted-in Turkish wake profile loads eagerly."""
        if self._config.asr_profile not in {"whisper-tr", _ONLINE_TR}:
            return False
        from aura_core.application.full_duplex_session import SpeechPreparationError

        async with self._lock:
            work = asyncio.create_task(asyncio.to_thread(self._prepare_turkish))
            try:
                return await asyncio.shield(work)
            except asyncio.CancelledError:
                # The native loader may still be using the shared provider.
                await asyncio.gather(work, return_exceptions=True)
                raise
            except Exception:
                raise SpeechPreparationError(
                    "Yerel Türkçe ses modeli hazırlanamadı; mikrofon oturumu açılmadı."
                ) from None

    def _finish_turkish(self, samples: list[np.ndarray]) -> str:
        # Whisper accepts a WAV container through the existing guarded STT
        # runtime. These are command frames only, never the wake frame.
        pcm = np.concatenate(samples)
        signed = np.rint(np.clip(pcm, -1.0, 1.0) * 32767).astype("<i2")
        data = io.BytesIO()
        with wave.open(data, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(signed.tobytes())
        text, _ = self._whisper.transcribe_bytes(
            data.getvalue(), language="tr", local_files_only=True,
            options={"beam_size": 3, "temperature": 0.0,
                     "vad_filter": True, "condition_on_previous_text": False},
        )
        return text.strip()[:8000]

    def _new_command_stream(self):
        stream = self._asr.create_stream()
        if getattr(getattr(self, "_config", None), "asr_profile", None) == _ONLINE_TR:
            stream.set_option("language", "tr-TR")
        return stream

    def _feed(self, session_id: str, samples: np.ndarray, end: bool) -> dict[str, object]:
        if self._kws is None:
            self._load()
        state = self._sessions.get(session_id)
        if state is None:
            if len(self._sessions) >= 4:
                raise RuntimeError("Too many active recognition sessions")
            state = {"wake": False, "kws_stream": self._kws.create_stream(), "asr_stream": None}
            self._sessions[session_id] = state
        if state["wake"] and state.get("armed_until", 0) < time.monotonic():
            state = {"wake": False, "kws_stream": self._kws.create_stream(), "asr_stream": None}
            self._sessions[session_id] = state
        turkish = getattr(self, "_whisper", None) is not None
        wake_detected = False
        command_decoded = False
        transcript = ""
        if not state["wake"]:
            if _feed_wake_chunk(self._kws, state["kws_stream"], samples):
                state["wake"] = True
                if turkish:
                    state.update(command_frames=[], command_samples=0)
                else:
                    state["asr_stream"] = self._new_command_stream()
                wake_detected = True
                # Never replay wake-word samples as a command: avoids ASR echo.
        elif turkish:
            if samples.size:
                state["command_samples"] += samples.size
                if state["command_samples"] > _MAX_COMMAND_SAMPLES:
                    self._sessions.pop(session_id, None)
                    raise ValueError("Turkish command exceeded the sample limit")
                state["command_frames"].append(samples)
            if end and state["command_frames"]:
                frames = state["command_frames"]
                state.update(command_frames=[], command_samples=0)
                try:
                    transcript = self._finish_turkish(frames)
                    command_decoded = True
                except Exception:
                    self._sessions.pop(session_id, None)
                    raise RuntimeError("Yerel Türkçe konuşma modeli çalıştırılamadı.") from None
        else:
            asr_stream = state["asr_stream"]
            if samples.size:
                if getattr(getattr(self, "_config", None), "asr_profile", None) == _ONLINE_TR:
                    state["online_samples"] = state.get("online_samples", 0) + samples.size
                    if state["online_samples"] > _MAX_COMMAND_SAMPLES:
                        self._sessions.pop(session_id, None)
                        raise ValueError("Turkish command exceeded the sample limit")
                asr_stream.accept_waveform(16000, samples)
                state["asr_received_pcm"] = True
            if end:
                if (state.get("asr_received_pcm")
                        and getattr(getattr(self, "_config", None), "asr_profile", None) == _ONLINE_TR):
                    asr_stream.accept_waveform(16000, np.zeros(4800, dtype=np.float32))
                asr_stream.input_finished()
            while self._asr.is_ready(asr_stream):
                self._asr.decode_stream(asr_stream)
            transcript = self._asr.get_result(asr_stream).strip()[:8000]
            command_decoded = end and state.get("asr_received_pcm", False)
        if wake_detected:
            state["armed_until"] = time.monotonic() + 10
        if end:
            if state["wake"] and not transcript and time.monotonic() < state.get("armed_until", 0):
                # Wake-only utterance: retain authorization-free listening for a
                # bounded time, but use a fresh ASR stream for the next phrase.
                if not turkish:
                    state["asr_stream"] = self._new_command_stream()
                    state["asr_received_pcm"] = False
                    state["online_samples"] = 0
            else:
                self._sessions.pop(session_id, None)
                state["wake"] = False
        return {"wake_detected": wake_detected, "transcript": transcript,
                "listening": bool(state["wake"]), "complete": end,
                "command_decoded": command_decoded}

    async def consume_pcm(self, payload: bytes, *, session_id: str, end: bool = False) -> dict[str, object]:
        if not session_id or len(session_id) > 128 or len(payload) > 6400 or len(payload) % 4:
            raise ValueError("Invalid bounded PCM chunk")
        if not payload and not end:
            raise ValueError("PCM chunk must not be empty")
        samples = np.frombuffer(payload, dtype="<f4")
        if not np.all(np.isfinite(samples)) or np.any(np.abs(samples) > 1.25):
            raise ValueError("PCM samples out of range")
        async with self._lock:
            work = asyncio.create_task(asyncio.to_thread(self._feed, session_id, samples.copy(), end))
            try:
                return await asyncio.shield(work)
            except asyncio.CancelledError:
                # Native work cannot be interrupted. Keep the stream lock
                # until it stops and discard all state from the cancelled turn.
                await asyncio.gather(work, return_exceptions=True)
                self._sessions.pop(session_id, None)
                raise

    async def close_session(self, session_id: str) -> None:
        async with self._lock:
            self._sessions.pop(session_id, None)

    async def transcribe(self, audio: bytes, *, session_id: str) -> str:
        """Legacy completed WebM path, retained for compatibility only."""
        if not audio or len(audio) > 20_000_000:
            raise ValueError("Invalid audio")
        import av
        with av.open(io.BytesIO(audio), "r") as container:
            frames = []
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=16000)
            for frame in container.decode(audio=0):
                frames.extend(resampler.resample(frame))
            frames.extend(resampler.resample(None))
            if not frames:
                return ""
            arr = np.concatenate([x.to_ndarray().reshape(-1) for x in frames]).astype("<f4")
        result = await self.consume_pcm(b"", session_id=session_id, end=True) if not arr.size else None
        if result is not None:
            return str(result["transcript"])
        for offset in range(0, arr.size, 1600):
            result = await self.consume_pcm(arr[offset:offset + 1600].tobytes(),
                                            session_id=session_id, end=False)
        last = await self.consume_pcm(b"", session_id=session_id, end=True)
        return str(last["transcript"])
