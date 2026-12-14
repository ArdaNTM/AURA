"""Offline Turkish streaming ASR diagnostic; not a runtime provider or wake test."""
from __future__ import annotations

import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import re
import sys
import time
import wave

FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")
NATIVE_VERSION = "2.0.4"
RATE = 16000
FRAMES = RATE // 10
MAX_FRAMES = RATE * 15


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Tekrarlanan özet alanı.")
    return result


def pins(directory: Path, manifest: Path) -> dict[str, Path]:
    with manifest.open("rb") as f:
        raw = f.read(4097)
    if len(raw) > 4096:
        raise ValueError("Özet dosyası çok büyük.")
    expected = json.loads(raw, object_pairs_hook=_unique)
    if not isinstance(expected, dict) or set(expected) != set(FILES):
        raise ValueError("Tam olarak dört model özeti gerekli.")
    result = {}
    for name in FILES:
        value = expected[name]
        path = directory / name
        if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{64}", value):
            raise ValueError("Geçersiz SHA-256.")
        if path.is_symlink() or not path.is_file():
            raise ValueError("Düzenli yerel model dosyası gerekli.")
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != value:
                raise ValueError("Model özeti eşleşmedi.")
        result[name] = path
    return result


def decode(recognizer, audio, np, *, include_text=False, clock=time.perf_counter):
    if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate(), audio.getcomptype()) != (1, 2, RATE, "NONE"):
        raise ValueError("16 kHz, tek kanallı PCM16 WAV gerekli.")
    total = audio.getnframes()
    if not 0 < total <= MAX_FRAMES:
        raise ValueError("WAV 0–15 saniye aralığında olmalı.")
    stream = recognizer.create_stream()
    stream.set_option("language", "tr-TR")
    tail_ms = 0.0
    decode_ms = 0.0
    first = None
    changed = 0
    previous = ""
    for offset in range(0, total, FRAMES):
        count = min(FRAMES, total - offset)
        raw = audio.readframes(count)
        if len(raw) != count * 2:
            raise ValueError("Eksik PCM verisi.")
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
        started = clock()
        stream.accept_waveform(RATE, samples)
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        current = recognizer.get_result(stream).strip()
        elapsed = (clock() - started) * 1000
        decode_ms += elapsed
        arrival = (offset + count) * 1000 / RATE
        tail_ms = max(arrival, tail_ms) + elapsed
        if current and current != previous:
            changed += 1
            if first is None:
                first = {"audio_ms": arrival, "modeled_ready_ms": round(tail_ms, 2)}
        previous = current
    started = clock()
    stream.accept_waveform(RATE, np.zeros(4800, dtype=np.float32))
    stream.input_finished()
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)
    final = recognizer.get_result(stream).strip()
    flush_ms = (clock() - started) * 1000
    duration = total * 1000 / RATE
    result = dict(scope="offline_file_only", language="tr-TR", audio_ms=duration,
                  partial_updates=changed, first_partial=first, decode_wall_ms=round(decode_ms, 2),
                  flush_wall_ms=round(flush_ms, 2), modeled_final_lag_ms=round(tail_ms - duration + flush_ms, 2),
                  final_characters=len(final))
    if include_text:
        result["final_text"] = final
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--model-pins", type=Path, required=True)
    parser.add_argument("--wav", type=Path, required=True)
    parser.add_argument("--ack-local-evaluation", action="store_true", required=True)
    parser.add_argument("--include-text", action="store_true")
    args = parser.parse_args()
    try:
        paths = pins(args.model_dir, args.model_pins)
        if any(version(package) != NATIVE_VERSION for package in ("sherpa-onnx", "sherpa-onnx-core")):
            raise ValueError("sherpa-onnx ve sherpa-onnx-core 2.0.4 gerekli.")
        import numpy as np
        import sherpa_onnx

        recognizer = sherpa_onnx.OnlineRecognizer.from_transducer(
            tokens=str(paths["tokens.txt"]), encoder=str(paths["encoder.int8.onnx"]),
            decoder=str(paths["decoder.int8.onnx"]), joiner=str(paths["joiner.int8.onnx"]),
            num_threads=2, sample_rate=RATE, feature_dim=80, decoding_method="greedy_search",
            enable_endpoint_detection=False, provider="cpu",
        )
        with wave.open(str(args.wav), "rb") as audio:
            result = decode(recognizer, audio, np, include_text=args.include_text)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, ImportError, RuntimeError, EOFError, wave.Error) as exc:
        print(f"Yerel deneme tamamlanmadı: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
