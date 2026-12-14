"""Contract checks for the offline ASR runner, not native model acceptance."""
import hashlib
import io
import json
from pathlib import Path
import runpy
import wave

import numpy as np
import pytest


eval_stream = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/evaluate_nirvana_stream.py"))


def test_model_pins_reject_unexpected_shape_and_changed_bytes(tmp_path):
    record = {}
    manifest = tmp_path / "manifest.json"
    for name in eval_stream["FILES"]:
        (tmp_path / name).write_bytes(name.encode())
        record[name] = hashlib.sha256(name.encode()).hexdigest()
    manifest.write_text(json.dumps(record))
    assert set(eval_stream["pins"](tmp_path, manifest)) == set(record)
    manifest.write_text('{"tokens.txt": "one", "tokens.txt": "two"}')
    with pytest.raises(ValueError):
        eval_stream["pins"](tmp_path, manifest)
    manifest.write_text(json.dumps(record))
    (tmp_path / "tokens.txt").write_bytes(b"changed")
    with pytest.raises(ValueError):
        eval_stream["pins"](tmp_path, manifest)


def test_one_native_stream_contract_bounds_pcm_and_reports_replacements_without_text():
    packets = []

    class Stream:
        def set_option(self, name, value):
            assert (name, value) == ("language", "tr-TR")

        def accept_waveform(self, rate, samples):
            assert rate == 16000
            packets.append(len(samples))

        def input_finished(self):
            assert packets[-1] == 4800

    class Recognizer:
        def create_stream(self):
            return Stream()

        def is_ready(self, _stream):
            return False

        def get_result(self, _stream):
            return ("merhaba", "merhaba dünya", "merhaba dünya")[len(packets)-1]

    raw = io.BytesIO()
    with wave.open(raw, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(bytes(4800))
    raw.seek(0)
    with wave.open(raw, "rb") as audio:
        result = eval_stream["decode"](Recognizer(), audio, np, clock=lambda: 0)
    assert packets == [1600, 800, 4800]
    assert result["audio_ms"] == 150
    assert result["first_partial"] == {"audio_ms": 100, "modeled_ready_ms": 100}
    assert result["partial_updates"] == 2 and result["modeled_final_lag_ms"] == 0
    assert result["final_characters"] == len("merhaba dünya")
    assert "final_text" not in result
