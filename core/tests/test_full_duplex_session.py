from __future__ import annotations

import asyncio
from datetime import datetime, time, timezone

import pytest

from aura_core.application.full_duplex_session import (
    ControlledVisionService, FasterWhisperRecognizer, FullDuplexSessionManager,
    ProactiveNotifier,
)


class Recognizer:
    async def transcribe(self, audio, *, session_id):
        return "stop please"


class Synthesizer:
    async def synthesize(self, text, *, session_id):
        await asyncio.sleep(0)
        return text.encode()


class Player:
    def __init__(self):
        self.started = asyncio.Event()
        self.stopped = 0
        self.cancelled = False

    async def play(self, audio, *, session_id):
        self.started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            self.cancelled = True
            raise

    async def stop(self, *, session_id):
        self.stopped += 1


def test_full_duplex_session_interrupts_active_playback_on_incoming_audio():
    async def scenario():
        player = Player()
        session = FullDuplexSessionManager(
            recognizer=Recognizer(), synthesizer=Synthesizer(), player=player,
        )
        await session.start("session-1")
        speech = asyncio.create_task(session.speak("Hello there"))
        await asyncio.wait_for(player.started.wait(), timeout=1)
        transcript = await session.ingest_audio(b"audio bytes")
        with pytest.raises(asyncio.CancelledError):
            await speech
        assert transcript == "stop please"
        assert player.cancelled is True
        assert player.stopped >= 1
        assert session.snapshot().state == "listening"
        await session.close()
    asyncio.run(scenario())


def test_vision_requires_explicit_consent_before_capture():
    class Capture:
        def __init__(self):
            self.calls = 0

        async def capture(self):
            self.calls += 1
            return b"image"

    class Vision:
        async def describe(self, image, *, prompt):
            return "A desktop with a terminal."

    async def scenario():
        capture = Capture()
        vision = ControlledVisionService(
            capture=capture, provider=Vision(), consent=lambda _: False,
        )
        with pytest.raises(PermissionError):
            await vision.describe_screen(principal_id="alice")
        assert capture.calls == 0
    asyncio.run(scenario())


def test_proactive_notifications_respect_opt_in_quiet_hours_and_daily_budget():
    async def scenario():
        delivered = []
        async def deliver(**kwargs):
            delivered.append(kwargs)
        notifier = ProactiveNotifier(
            deliver=deliver, budget_per_day=1,
            quiet_start=time(22, 0), quiet_end=time(8, 0),
        )
        night = datetime(2026, 10, 21, 23, 0, tzinfo=timezone.utc)
        morning = datetime(2026, 10, 22, 9, 0, tzinfo=timezone.utc)
        assert not await notifier.notify(
            principal_id="alice", message="quiet", opted_in=True, now=night,
        )
        assert not await notifier.notify(
            principal_id="alice", message="not opted in", opted_in=False, now=morning,
        )
        assert await notifier.notify(
            principal_id="alice", message="one update", opted_in=True, now=morning,
        )
        assert not await notifier.notify(
            principal_id="alice", message="second update", opted_in=True, now=morning,
        )
        assert len(delivered) == 1
    asyncio.run(scenario())


def test_faster_whisper_recognizer_decodes_audio_and_passes_samples_to_model(monkeypatch):
    import sys
    import types
    import numpy as np

    observed = {}
    monkeypatch.setenv("AURA_STT_BEAM_SIZE", "3")

    class AudioFrame:
        def __init__(self, values):
            self.values = np.asarray(values, dtype=np.float32).reshape(1, -1)

        def to_ndarray(self):
            return self.values

    class Resampler:
        def __init__(self, *, format, layout, rate):
            observed["resampler"] = (format, layout, rate)

        def resample(self, frame):
            if frame is None:
                return []
            return [AudioFrame([0.1, -0.2, 0.3])]

    class Stream:
        type = "audio"
        index = 0

    class Container:
        streams = [Stream()]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def decode(self, *, audio):
            observed["audio_stream_index"] = audio
            return [object()]

    def open_audio(source, *, mode):
        observed["source_type"] = type(source)
        observed["mode"] = mode
        return Container()

    fake_av = types.SimpleNamespace(
        open=open_audio,
        AudioResampler=Resampler,
    )

    class Segment:
        text = " decoded speech "

    class Model:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, samples, **kwargs):
            observed["samples"] = samples
            observed["transcribe_kwargs"] = kwargs
            return iter([Segment()]), object()

    fake_whisper = types.SimpleNamespace(WhisperModel=Model)
    monkeypatch.setitem(sys.modules, "av", fake_av)
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_whisper)

    async def scenario():
        recognizer = FasterWhisperRecognizer()
        assert await recognizer.transcribe(b"encoded audio", session_id="session-1") == "decoded speech"

    asyncio.run(scenario())

    assert observed["source_type"] is __import__("io").BytesIO
    assert observed["mode"] == "r"
    assert observed["resampler"] == ("fltp", "mono", 16000)
    assert observed["audio_stream_index"] == 0
    assert isinstance(observed["samples"], np.ndarray)
    assert observed["samples"].dtype == np.float32
    assert observed["samples"].tolist() == pytest.approx([0.1, -0.2, 0.3])
    assert observed["transcribe_kwargs"] == {
        "language": "tr", "beam_size": 3, "vad_filter": True,
        "vad_parameters": {"min_silence_duration_ms": 300, "speech_pad_ms": 300},
        "temperature": 0.0, "condition_on_previous_text": False,
    }



def test_vision_denial_never_calls_provider_and_supports_async_consent():
    class Capture:
        def __init__(self):
            self.calls = 0

        async def capture(self):
            self.calls += 1
            return b"image"

    class Vision:
        def __init__(self):
            self.calls = 0

        async def describe(self, image, *, prompt):
            self.calls += 1
            return "description"

    async def scenario():
        capture = Capture()
        vision = Vision()

        async def deny(_principal):
            await asyncio.sleep(0)
            return False

        service = ControlledVisionService(
            capture=capture, provider=vision, consent=deny,
        )
        with pytest.raises(PermissionError):
            await service.describe_screen(principal_id="alice")
        assert capture.calls == 0
        assert vision.calls == 0

    asyncio.run(scenario())


def test_vision_rejects_oversized_capture_before_provider_dispatch():
    class Capture:
        async def capture(self):
            return b"0123456789"

    class Vision:
        def __init__(self):
            self.calls = 0

        async def describe(self, image, *, prompt):
            self.calls += 1
            return "description"

    async def scenario():
        vision = Vision()
        service = ControlledVisionService(
            capture=Capture(), provider=vision, consent=lambda _: True,
            max_image_bytes=4,
        )
        with pytest.raises(ValueError, match="exceeds configured bounds"):
            await service.describe_screen(principal_id="alice")
        assert vision.calls == 0

    asyncio.run(scenario())


def test_vision_bounds_prompt_and_output():
    class Capture:
        async def capture(self):
            return b"image"

    class Vision:
        def __init__(self):
            self.prompt = None

        async def describe(self, image, *, prompt):
            self.prompt = prompt
            return "x" * 9000

    async def scenario():
        vision = Vision()
        service = ControlledVisionService(
            capture=Capture(), provider=vision, consent=lambda _: True,
        )
        result = await service.describe_screen(
            principal_id="alice", prompt="p" * 1000,
        )
        assert vision.prompt == "p" * 1000
        assert len(result) == 8000

    asyncio.run(scenario())


@pytest.mark.parametrize("cuda_failure", [False, True])
def test_stt_timing_logs_stages_without_recording_content(monkeypatch, caplog, cuda_failure):
    from types import SimpleNamespace
    from aura_core.application import full_duplex_session as voice

    recognizer = FasterWhisperRecognizer()
    loads = []
    inputs = []

    class Model:
        def __init__(self, device):
            self.device = device

        def transcribe(self, samples, **kwargs):
            inputs.append(samples)
            if self.device == "cuda":
                raise RuntimeError("unavailable")
            return iter([SimpleNamespace(text="private transcript")]), SimpleNamespace(language="tr")

    def load(device, precision):
        loads.append((device, precision))
        return Model(device)

    pcm = object()
    monkeypatch.setattr(recognizer, "_decode_audio", lambda _audio: pcm)
    monkeypatch.setattr(recognizer, "_runtime", lambda: ("cuda", "float16") if cuda_failure else ("cpu", "int8"))
    monkeypatch.setattr(recognizer, "_load_model", load)
    monkeypatch.setattr(voice, "clock", SimpleNamespace(perf_counter=iter(n / 1000 for n in range(100)).__next__))

    with caplog.at_level("INFO", logger=voice.__name__):
        for _ in range(2):
            assert recognizer.transcribe_bytes(
                b"private audio", language="tr", options={"initial_prompt": "private prompt"},
            ) == ("private transcript", "tr")

    messages = [record.getMessage() for record in caplog.records if record.getMessage().startswith("STT timings:")]
    assert len(messages) == 2
    assert f"device=cpu fallback_attempted={cuda_failure}" in messages[0]
    assert "model_ms=0.0" not in messages[0]
    assert "device=cpu fallback_attempted=False" in messages[1]
    assert "model_ms=0.0" in messages[1]
    for message in messages:
        assert all(field in message for field in ("queue_ms=", "decode_ms=", "inference_ms=", "total_ms="))
        assert "private" not in message
    assert loads == ([("cuda", "float16"), ("cpu", "int8")] if cuda_failure else [("cpu", "int8")])
    assert inputs == [pcm] * (3 if cuda_failure else 2)


def test_benchmark_model_lookup_is_offline_and_requires_tokenizer(monkeypatch, tmp_path):
    import sys
    from types import ModuleType
    from aura_core.application import full_duplex_session as speech

    model_dir = tmp_path / "cached"
    model_dir.mkdir()
    packages = ModuleType("faster_whisper")
    utils = ModuleType("faster_whisper.utils")
    called = []

    def cache_lookup(name, *, local_files_only):
        assert local_files_only is True
        called.append(("lookup", name))
        return str(model_dir)

    def constructor(model, **kwargs):
        assert kwargs["local_files_only"] is True
        called.append(("load", model))
        return object()

    packages.WhisperModel = constructor
    utils.download_model = cache_lookup
    monkeypatch.setitem(sys.modules, "faster_whisper", packages)
    monkeypatch.setitem(sys.modules, "faster_whisper.utils", utils)
    monkeypatch.setattr(speech, "configured_whisper_model", lambda *_: "test-model")
    checker = speech.FasterWhisperRecognizer()
    with pytest.raises(ValueError, match="tokenizer"):
        checker._load_model("cpu", "int8", local_files_only=True)
    assert called == [("lookup", "test-model")]
    (model_dir / "tokenizer.json").write_text("{}")
    checker._load_model("cpu", "int8", local_files_only=True)
    assert called[-1] == ("load", str(model_dir))


def test_speech_inline_returns_only_to_requester_without_legacy_event():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from aura_core.application.full_duplex_session import EventBusAudioPlayer
    from aura_core.application.speech_api import router, authenticated_principal
    from aura_core.kernel.events import EventBus

    audio = {"audio_base64": "UklGRg==", "mime_type": "audio/wav"}
    spoken = []

    class LocalSynth:
        async def synthesize(self, text, *, session_id):
            spoken.append((text, session_id))
            return audio

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[authenticated_principal] = lambda: "test-local"
    bus = EventBus()
    bus.subscribe("*", lambda event: None)
    app.state.speech_session_manager = FullDuplexSessionManager(
        recognizer=Recognizer(), synthesizer=LocalSynth(),
        player=EventBusAudioPlayer(bus),
    )
    broadcasts = []
    bus.subscribe("SpeechAudioReady", lambda event: broadcasts.append(dict(event.payload)))
    body = {"session_id": "valid", "text": "Türkçe ses", "confirmed": True}
    with TestClient(app) as client:
        assert client.post("/api/speech/sessions", json=body).status_code == 200
        inline = {**body, "return_audio": True}
        assert client.post("/api/speech/sessions/speak", json={**inline, "confirmed": False}).status_code == 409
        assert client.post("/api/speech/sessions/speak", json={**inline, "session_id": "wrong"}).status_code == 404
        assert client.post("/api/speech/sessions/speak", json={**inline, "return_audio": "true"}).status_code == 422
        assert not spoken
        result = client.post("/api/speech/sessions/speak", json=inline)
        assert result.status_code == 200
        assert result.headers["Cache-Control"] == "no-store"
        assert result.json()["audio"] == audio
        assert spoken == [(body["text"], "valid")]
        while asyncio.run(bus.dispatch_once()):
            pass
        assert not broadcasts
        # The older path still uses SSE and receives no audio body.
        result = client.post("/api/speech/sessions/speak", json=body)
        assert result.status_code == 200 and "audio" not in result.json()
        assert asyncio.run(bus.dispatch_once())
        assert broadcasts == [{"session_id": "valid", **audio}]
        audio["audio_base64"] = "!" * 16_000_001
        assert client.post("/api/speech/sessions/speak", json=inline).status_code == 502


def test_session_preparation_cannot_leave_microphone_session_after_disconnect():
    class WarmingRecognizer:
        def __init__(self):
            self.calls = 0

        async def prepare_session(self):
            self.calls += 1
            return True

    async def scenario():
        recognizer = WarmingRecognizer()
        session = FullDuplexSessionManager(
            recognizer=recognizer, synthesizer=Synthesizer(), player=Player(),
        )

        async def disconnected():
            return True

        with pytest.raises(RuntimeError, match="bağlantı kapandı"):
            await session.start("old", disconnected=disconnected)
        assert session.snapshot().state == "idle"
        assert not session.snapshot().session_id
        assert (await session.start("new")).session_id == "new"
        assert (await session.start("new")).session_id == "new"
        assert recognizer.calls == 2

    asyncio.run(scenario())
