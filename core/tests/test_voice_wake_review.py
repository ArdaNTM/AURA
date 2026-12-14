"""Wake review should test the production detector without arming anything."""
import io
import json
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from aura_core.voice import wake_review
from aura_core.voice.sherpa_onnx import SherpaOnnxConfig


def wav_bytes(value, *, count=4700, channels=1, rate=16000):
    result = io.BytesIO()
    with wave.open(result, "wb") as writer:
        writer.setparams((channels, 2, rate, count, "NONE", "not compressed"))
        writer.writeframes(np.full(count * channels, value, dtype="<i2").tobytes())
    return result.getvalue()


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    def make(name, content):
        path = tmp_path / name
        path.write_bytes(content)
        return path

    for asset in ("TOKENS", "ENCODER", "DECODER", "JOINER", "KEYWORDS"):
        monkeypatch.setenv(f"AURA_SHERPA_KWS_{asset}_PATH", str(make(asset, asset.encode())))
    monkeypatch.setenv("AURA_SHERPA_MODEL_LICENSE_ACCEPTED", "1")
    monkeypatch.delenv("AURA_NIRVANA_VOICE_ENABLED", raising=False)
    return make


def test_cli_runs_exact_stream_input_and_never_arms_session(fixture, monkeypatch, capsys):
    wake = fixture("private-wake.wav", wav_bytes(32767))
    missed = fixture("private-missed.wav", wav_bytes(-32768))
    normal = fixture("private-normal.wav", wav_bytes(0))
    false = fixture("private-false.wav", wav_bytes(16000))
    streams = []
    calls = []

    class Spotter:
        def __init__(self, **arguments):
            assert arguments["num_threads"] == 1
            assert arguments["provider"] == "cpu"
            assert arguments["sample_rate"] == 16000
            assert arguments["feature_dim"] == 80
            assert "keywords_threshold" not in arguments
            calls.append(arguments)

        def create_stream(self):
            stream = SimpleNamespace(chunks=[], ready=False)
            def accept(rate, data):
                assert rate == 16000
                assert data.dtype == np.float32
                stream.chunks.append(data.copy())
                stream.ready = True
            stream.accept_waveform = accept
            streams.append(stream)
            return stream

        def is_ready(self, stream):
            return stream.ready

        def decode_stream(self, stream):
            stream.ready = False

        def get_result(self, stream):
            value = stream.chunks[-1][0]
            if value > 0.9 and len(stream.chunks) == 2:
                return "HEY_AURA"
            if 0.4 < value < 0.6 and len(stream.chunks) == 3:
                return "HEY_AURA"
            return "AURA"

    monkeypatch.setitem(sys.modules, "sherpa_onnx", SimpleNamespace(KeywordSpotter=Spotter))
    args = ["--positive", str(wake), "--positive", str(missed),
            "--negative", str(normal), "--negative", str(false)]
    assert wake_review.main(args) == 0
    stdout = capsys.readouterr().out
    assert "private" not in stdout and str(wake.parent) not in stdout
    report = json.loads(stdout)
    assert report["mode"] == "offline_selected_wav_only"
    assert len(report["model_sha256"]) == 5
    assert len(calls) == 1 and len(streams) == 4
    assert [len(c) for c in streams[0].chunks] == [1600, 1600]
    assert [len(c) for c in streams[3].chunks] == [1600, 1600, 1500]
    assert streams[1].chunks[0][0] == -1
    assert [report[key] for key in ("wake_detected", "wake_missed", "false_wake", "no_wake_correct")] == [1, 1, 1, 1]
    assert [case["audio_ms_to_detect"] for case in report["cases"]] == [200, None, None, 293.75]


@pytest.mark.parametrize("kind", ["duplicate", "stereo", "over10", "bad_rate", "short",
                                  "malformed_big_pcm", "symlink", "empty", "wrong_riff"])
def test_invalid_clips_fail_before_native_model(fixture, monkeypatch, kind):
    positive = fixture("positive.wav", wav_bytes(1))
    invalid = {
        "duplicate": wav_bytes(1),
        "stereo": wav_bytes(2, channels=2),
        "over10": wav_bytes(2, count=160001),
        "bad_rate": wav_bytes(2, rate=24000),
        "short": wav_bytes(2)[:-1],
        "empty": wav_bytes(2, count=0),
        "malformed_big_pcm": wav_bytes(2)[:40] + b"\x00\x00\x01\x00" + wav_bytes(2)[44:],
        "wrong_riff": b"x" + wav_bytes(2)[1:],
        "symlink": None,
    }[kind]
    if invalid is None:
        negative = positive.parent / "symlink.wav"
        try:
            negative.symlink_to(positive)
        except OSError:
            pytest.skip("symlink permission unavailable")
    else:
        negative = fixture("negative.wav", invalid)
    monkeypatch.setattr(wake_review, "_new_keyword_spotter", lambda config: pytest.fail("native loader"))
    with pytest.raises(wake_review.WakeReviewError):
        wake_review.review(SherpaOnnxConfig.from_env(), positive=[positive], negative=[negative])


def test_false_report_not_emitted_when_model_changed_or_lacks_license(fixture, monkeypatch, capsys):
    positive = fixture("positive.wav", wav_bytes(1))
    negative = fixture("negative.wav", wav_bytes(2))
    args = ["--positive", str(positive), "--negative", str(negative)]
    monkeypatch.setenv("AURA_SHERPA_MODEL_LICENSE_ACCEPTED", "0")
    with pytest.raises(SystemExit) as exc:
        wake_review.main(args)
    assert exc.value.code == 2
    assert not capsys.readouterr().out
    monkeypatch.setenv("AURA_SHERPA_MODEL_LICENSE_ACCEPTED", "1")

    class ChangesProfile:
        def create_stream(self):
            return SimpleNamespace(accept_waveform=lambda *_: None)

        def is_ready(self, _):
            return False

        def get_result(self, _):
            Path(positive.parent / "KEYWORDS").write_bytes(b"edited")
            return ""

    monkeypatch.setattr(wake_review, "_new_keyword_spotter", lambda config: ChangesProfile())
    with pytest.raises(SystemExit) as exc:
        wake_review.main(args)
    assert exc.value.code == 2
    out = capsys.readouterr()
    assert not out.out
    assert "inceleme sırasında değişti" in out.err
