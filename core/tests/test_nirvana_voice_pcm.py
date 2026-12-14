"""Provider isolation and bounded stream regressions."""
import asyncio
import numpy as np
import pytest
from aura_core.voice.sherpa_onnx import SherpaOnnxConfig, SherpaOnnxRecognizer


def test_separate_kws_asr_profiles(tmp_path, monkeypatch):
    paths = {
        "KWS_TOKENS": "kws/tokens.txt", "KWS_ENCODER": "kws/encoder.onnx",
        "KWS_DECODER": "kws/decoder.onnx", "KWS_JOINER": "kws/joiner.onnx",
        "KWS_KEYWORDS": "kws/keywords.txt", "ASR_TOKENS": "asr/tokens.txt",
        "ASR_ENCODER": "asr/encoder.onnx", "ASR_DECODER": "asr/decoder.onnx",
        "ASR_JOINER": "asr/joiner.onnx",
    }
    for key, name in paths.items():
        file = tmp_path / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"test-asset")
        monkeypatch.setenv("AURA_SHERPA_" + key + "_PATH", str(file))
    monkeypatch.setenv("AURA_NIRVANA_VOICE_ENABLED", "1")
    monkeypatch.setenv("AURA_SHERPA_MODEL_LICENSE_ACCEPTED", "1")
    monkeypatch.setattr("aura_core.voice.sherpa_onnx.importlib.util.find_spec", lambda name: object())
    cfg = SherpaOnnxConfig.from_env()
    assert cfg.health()["available"]
    assert cfg.health()["kws_language"] == "en"
    assert cfg.kws_encoder_path != cfg.asr_encoder_path
    monkeypatch.setenv("AURA_SHERPA_ASR_ENCODER_PATH", str(cfg.kws_encoder_path))
    assert not SherpaOnnxConfig.from_env().health()["available"]


class Stream:
    def __init__(self):
        self.parts = []
    def accept_waveform(self, sample_rate, samples):
        assert sample_rate == 16000
        self.parts.append(samples.copy())
    def input_finished(self):
        pass


class KWS:
    label = "HEY_AURA"

    def create_stream(self):
        return Stream()
    def is_ready(self, stream):
        return False
    def get_result(self, stream):
        return self.label if stream.parts else ""


class ASR:
    def create_stream(self):
        return Stream()
    def is_ready(self, stream):
        return False
    def get_result(self, stream):
        return "takvimi aç" if stream.parts else ""


def test_wake_audio_is_not_replayed_to_asr_and_pcm_is_validated():
    async def run():
        r = object.__new__(SherpaOnnxRecognizer)
        r._lock = asyncio.Lock()
        r._kws = KWS()
        r._asr = ASR()
        r._sessions = {}
        data = np.zeros(1600, dtype="<f4").tobytes()
        first = await r.consume_pcm(data, session_id="test")
        assert first["wake_detected"]
        assert r._sessions["test"]["asr_stream"].parts == []
        result = await r.consume_pcm(data, session_id="test", end=True)
        assert result["transcript"] == "takvimi aç"
        assert "test" not in r._sessions
        with pytest.raises(ValueError):
            await r.consume_pcm(b"bad", session_id="test")
        with pytest.raises(ValueError):
            await r.consume_pcm(np.full(1600, np.nan, dtype="<f4").tobytes(), session_id="test")
    asyncio.run(run())

@pytest.mark.parametrize("label", ["", "AURA", "HEY_AURA_PLEASE", "OTHER"])
def test_other_keyword_labels_do_not_arm_asr(label):
    async def run():
        r = object.__new__(SherpaOnnxRecognizer)
        r._lock = asyncio.Lock()
        r._kws = KWS()
        r._kws.label = label
        r._asr = ASR()
        r._sessions = {}
        data = np.zeros(1600, dtype="<f4").tobytes()
        first = await r.consume_pcm(data, session_id="test")
        assert not first["wake_detected"]
        assert not first["listening"]
        assert r._sessions["test"]["asr_stream"] is None
        final = await r.consume_pcm(b"", session_id="test", end=True)
        assert not final["wake_detected"]
        assert final["transcript"] == ""
        assert "test" not in r._sessions
    asyncio.run(run())


@pytest.fixture
def turkish_config(tmp_path, monkeypatch):
    for suffix in ("TOKENS", "ENCODER", "DECODER", "JOINER", "KEYWORDS"):
        path = tmp_path / suffix
        path.touch()
        monkeypatch.setenv(f"AURA_SHERPA_KWS_{suffix}_PATH", str(path))
    model = tmp_path / "whisper"
    model.mkdir()
    for name in ("config.json", "model.bin", "tokenizer.json"):
        (model / name).touch()
    monkeypatch.setenv("AURA_NIRVANA_VOICE_ENABLED", "1")
    monkeypatch.setenv("AURA_SHERPA_MODEL_LICENSE_ACCEPTED", "1")
    monkeypatch.setenv("AURA_NIRVANA_ASR", "whisper-tr")
    monkeypatch.setenv("AURA_NIRVANA_WHISPER_MODEL_PATH", str(model))
    monkeypatch.setattr("aura_core.voice.sherpa_onnx.importlib.util.find_spec", lambda name: object())
    return SherpaOnnxConfig.from_env()


def test_turkish_config_uses_local_multilingual_model_not_english_transducer(
    turkish_config, monkeypatch
):
    cfg = turkish_config
    health = cfg.health()
    assert health["available"] and health["asr_language"] == "tr"
    assert health["asr_mode"] == "utterance_final"
    assert "asr_encoder" not in health["missing"]
    assert str(cfg.whisper_model_path) not in str(health)
    (cfg.whisper_model_path / "tokenizer.json").unlink()
    assert cfg.health()["missing"] == ["whisper_local_model"]
    assert not cfg.health()["available"]
    monkeypatch.setenv("AURA_NIRVANA_WHISPER_MODEL_PATH", "relative-model")
    assert not SherpaOnnxConfig.from_env().health()["available"]


def test_turkish_wake_http_only_transcribes_post_wake_pcm(turkish_config, monkeypatch):
    from types import SimpleNamespace
    import base64
    import sys
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from aura_core.application.full_duplex_session import FullDuplexSessionManager
    from aura_core.application.speech_api import router, authenticated_principal

    kws = KWS()
    kws.label = "AURA"
    monkeypatch.setitem(sys.modules, "sherpa_onnx",
                        SimpleNamespace(KeywordSpotter=lambda **kwargs: kws))
    frames, preparation = [], []

    class FakeWhisperModel:
        def __init__(self, path, *, device, compute_type, cpu_threads, local_files_only):
            assert path == str(turkish_config.whisper_model_path)
            assert device == "cpu" and local_files_only
            self.model = SimpleNamespace(is_multilingual=True)
            preparation.append("model")

        def transcribe(self, samples, *, language, vad_filter, **kwargs):
            assert language == "tr" and vad_filter
            frames.append(samples)
            return [SimpleNamespace(text="Bugün hava nasıl?")], SimpleNamespace(language="tr")

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=FakeWhisperModel))
    monkeypatch.setitem(sys.modules, "faster_whisper.vad",
                        SimpleNamespace(get_vad_model=lambda: preparation.append("vad")))
    monkeypatch.setenv("AURA_STT_DEVICE", "cpu")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[authenticated_principal] = lambda: "test-local"
    app.state.sherpa_onnx_config = turkish_config
    app.state.speech_session_manager = FullDuplexSessionManager(
        recognizer=SherpaOnnxRecognizer(turkish_config), synthesizer=None, player=None,
    )
    sid = {"session_id": "consented"}
    with TestClient(app) as client:
        assert client.get("/api/speech/health").status_code == 200
        assert client.post("/api/speech/sessions", json=sid).status_code == 409
        assert preparation == []
        assert client.post("/api/speech/sessions", json={**sid, "confirmed": True}).status_code == 200
        assert preparation == ["model", "vad"] and frames == []
        assert client.get("/api/speech/health").json()["latency"]["stt_prepare"]["count"] == 1

        def send(value=None, end=False):
            pcm = b"" if value is None else np.full(1600, value, dtype="<f4").tobytes()
            response = client.post("/api/speech/sessions/pcm", json={
                **sid, "pcm_base64": base64.b64encode(pcm).decode(), "end": end,
            })
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-store"
            return response.json()

        assert not send(0.1)["wake_detected"]
        assert not send(end=True)["listening"]
        kws.label = "HEY_AURA"
        assert send(0.2)["wake_detected"]
        assert send(end=True)["listening"]
        assert "stt_complete" not in client.get("/api/speech/health").json()["latency"]
        partial = send(0.5)
        assert partial["transcript"] == partial["partial_transcript"] == "" and frames == []
        final = send(end=True)
        assert final["transcript"] == "Bugün hava nasıl?"
        assert not final["listening"]
        assert len(frames) == 1 and len(frames[0]) == 1600
        assert np.allclose(frames[0], 0.5)
        assert send(end=True)["transcript"] == ""
        assert len(frames) == 1
        assert client.get("/api/speech/health").json()["latency"]["stt_complete"]["count"] == 1

        (turkish_config.whisper_model_path / "tokenizer.json").unlink()
        assert client.post("/api/speech/sessions", json={**sid, "confirmed": True}).status_code == 503


def test_owner_pcm_partial_replaces_hypothesis_without_committing_transcript():
    from aura_core.application.full_duplex_session import FullDuplexSessionManager

    class RevisingASR(ASR):
        def get_result(self, stream):
            return {1: "takvi", 2: "takvimi aç"}.get(len(stream.parts), "")

    async def run():
        recognizer = object.__new__(SherpaOnnxRecognizer)
        recognizer._config = SherpaOnnxConfig.from_env()
        recognizer._lock = asyncio.Lock()
        recognizer._kws = KWS()
        recognizer._asr = RevisingASR()
        recognizer._sessions = {}
        manager = FullDuplexSessionManager(recognizer=recognizer, synthesizer=None, player=None)
        await manager.start("owner-pcm")
        frame = np.zeros(1600, dtype="<f4").tobytes()

        wake = await manager.ingest_pcm(frame)
        assert wake["wake_detected"] and wake["partial_transcript"] == ""
        first = await manager.ingest_pcm(frame)
        second = await manager.ingest_pcm(frame)
        assert first["partial_transcript"] == "takvi"
        assert second["partial_transcript"] == "takvimi aç"
        assert first["transcript"] == second["transcript"] == manager.snapshot().last_transcript == ""
        final = await manager.ingest_pcm(b"", end=True)
        assert final["partial_transcript"] == ""
        assert final["transcript"] == manager.snapshot().last_transcript == "takvimi aç"
        assert not final["listening"]
        assert recognizer._sessions == {}

    asyncio.run(run())


def test_experimental_online_turkish_opt_in_digest_and_state(tmp_path, monkeypatch):
    from dataclasses import replace
    import hashlib
    from aura_core.voice import sherpa_onnx as voice

    kw, model = tmp_path / "kw", tmp_path / "model"
    kw.write_bytes(b"kw")
    model.write_bytes(b"model")
    digest = hashlib.sha256(b"model").hexdigest()
    config = SherpaOnnxConfig(
        True, True, kw, kw, kw, kw, kw, model, model, model, model,
        asr_profile="nemotron-tr-experimental", online_tr_sha256=(digest,) * 4,
    )
    monkeypatch.setattr(voice, "_exact_native_dependencies", lambda: True)
    monkeypatch.setattr(voice.importlib.util, "find_spec", lambda _: object())
    assert config.health()["reason"] == "experimental_profile_requires_opt_in"
    config = replace(config, online_tr_opt_in=True)
    assert config.health()["asr_language"] == "tr"
    assert config.health()["asr_mode"] == "streaming"
    voice._verify_online_tr_assets(config)
    model.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="digest mismatch"):
        voice._verify_online_tr_assets(config)

    class TurkishASR(ASR):
        def create_stream(self):
            stream = super().create_stream()
            stream.set_option = lambda key, value: setattr(stream, key, value)
            self.created = stream
            return stream

    async def exercise():
        recognizer = object.__new__(SherpaOnnxRecognizer)
        recognizer._config = config
        recognizer._lock = asyncio.Lock()
        recognizer._kws, recognizer._asr = KWS(), TurkishASR()
        recognizer._sessions = {}
        packet = np.zeros(1600, dtype="<f4").tobytes()
        wake = await recognizer.consume_pcm(packet, session_id="online")
        assert wake["wake_detected"] and not wake["transcript"]
        stream = recognizer._asr.created
        assert stream.language == "tr-TR" and not stream.parts
        partial = await recognizer.consume_pcm(packet, session_id="online")
        assert partial["transcript"] and recognizer._asr.created is stream
        end = await recognizer.consume_pcm(b"", session_id="online", end=True)
        assert end["command_decoded"] and "online" not in recognizer._sessions

    asyncio.run(exercise())
