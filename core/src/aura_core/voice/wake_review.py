"""One-shot private review of the configured Hey AURA acoustic model.

No microphone, ASR, model downloads, user action, session or report persistence.
Uses the live detector and 100 ms PCM cadence without padding or input_finished.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import stat
import wave
from pathlib import Path

import numpy as np

from .sherpa_onnx import SherpaOnnxConfig, _feed_wake_chunk, _new_keyword_spotter

_SAMPLE_RATE = 16000
_CHUNK_SAMPLES = 1600
_MAX_SAMPLES = 10 * _SAMPLE_RATE
_MAX_WAV_BYTES = 2 * _MAX_SAMPLES + 4096
_MAX_PER_GROUP = 24
_KWS_ASSETS = ("tokens", "encoder", "decoder", "joiner", "keywords")


class WakeReviewError(ValueError):
    """An input or comparison error safe to show to the local operator."""


def _read_clip(path: Path) -> bytes:
    # Explicit regular files only: a device, pipe or symlink is not a clip.
    if not stat.S_ISREG(path.lstat().st_mode):
        raise WakeReviewError("Girdi normal bir WAV dosyası olmalı.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as source:
        st = os.fstat(source.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX_WAV_BYTES:
            raise WakeReviewError("WAV boyutu sınırı aşıldı veya girdi normal dosya değil.")
        data = source.read(_MAX_WAV_BYTES + 1)
    if len(data) != st.st_size:
        raise WakeReviewError("WAV dosyası okunurken değişti.")
    if len(data) < 12 or int.from_bytes(data[4:8], "little") + 8 != len(data):
        raise WakeReviewError("Eksik WAV kapsayıcısı.")
    with wave.open(io.BytesIO(data), "rb") as sound:
        if (sound.getnchannels(), sound.getsampwidth(), sound.getframerate(), sound.getcomptype()) != (
            1, 2, _SAMPLE_RATE, "NONE",
        ):
            raise WakeReviewError("WAV biçimi 16 kHz, tek kanal, 16 bit PCM olmalı.")
        count = sound.getnframes()
        if not 1 <= count <= _MAX_SAMPLES:
            raise WakeReviewError("Her WAV en fazla 10 saniye olmalı ve ses örneği içermeli.")
        pcm = sound.readframes(count)
    if len(pcm) != 2 * count:
        raise WakeReviewError("WAV ses örnekleri eksik.")
    return pcm


def _profile_identity(config: SherpaOnnxConfig) -> dict[str, str]:
    if not config.license_accepted:
        raise WakeReviewError("Yerel Sherpa modelinin lisans kabulü gerekli.")
    identity = {}
    for asset in _KWS_ASSETS:
        path = getattr(config, f"kws_{asset}_path")
        if path is None or not path.is_absolute() or not path.is_file():
            raise WakeReviewError(f"Sherpa model dosyası eksik: {asset}.")
        with path.open("rb") as stream:
            identity[asset] = hashlib.file_digest(stream, "sha256").hexdigest()
    return identity


def review(config: SherpaOnnxConfig, *, positive: list[Path], negative: list[Path]) -> dict:
    if not 1 <= len(positive) <= _MAX_PER_GROUP or not 1 <= len(negative) <= _MAX_PER_GROUP:
        raise WakeReviewError("Her grup için 1–24 ayrı WAV dosyası seç.")
    identity = _profile_identity(config)
    clips = []
    seen = set()
    for expected, paths in ((True, positive), (False, negative)):
        for position, path in enumerate(paths, start=1):
            try:
                pcm = _read_clip(path)
            except (OSError, EOFError, wave.Error, ValueError):
                group = "pozitif" if expected else "negatif"
                raise WakeReviewError(
                    f"{group} örnek {position}: 16 kHz tek kanal 16 bit PCM, "
                    "en fazla 10 saniyelik eksiksiz ve normal WAV dosyası gerekli."
                ) from None
            digest = hashlib.sha256(pcm).digest()
            if digest in seen:
                raise WakeReviewError("Aynı PCM kaydı birden çok örnek olarak kullanılamaz.")
            seen.add(digest)
            clips.append((expected, position, pcm))

    kws = _new_keyword_spotter(config)
    cases = []
    for expected, position, pcm in clips:
        stream = kws.create_stream()
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / np.float32(32768)
        detect_ms = None
        for offset in range(0, len(samples), _CHUNK_SAMPLES):
            chunk = samples[offset : offset + _CHUNK_SAMPLES]
            if _feed_wake_chunk(kws, stream, chunk):
                detect_ms = round((offset + len(chunk)) * 1000 / _SAMPLE_RATE, 2)
                break
        cases.append({
            "group": "wake" if expected else "no_wake", "number": position,
            "detected": detect_ms is not None, "audio_ms_to_detect": detect_ms,
        })
    # Do not publish a result for a model/config changed during this run.
    if identity != _profile_identity(config):
        raise WakeReviewError("Sherpa model dosyaları inceleme sırasında değişti.")
    true_wakes = sum(case["detected"] for case in cases if case["group"] == "wake")
    false_wakes = sum(case["detected"] for case in cases if case["group"] == "no_wake")
    return {
        "mode": "offline_selected_wav_only", "schema": 1, "sample_rate_hz": _SAMPLE_RATE,
        "chunk_ms": 100, "model_sha256": identity,
        "wake_detected": true_wakes, "wake_missed": len(positive) - true_wakes,
        "false_wake": false_wakes, "no_wake_correct": len(negative) - false_wakes,
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seçilen WAV’larda yerel Hey AURA algılama incelemesi.")
    parser.add_argument("--positive", type=Path, action="append", required=True,
                        help="İçinde Hey AURA geçen WAV (tekrarlanabilir).")
    parser.add_argument("--negative", type=Path, action="append", required=True,
                        help="Uyandırma olmaması gereken WAV (tekrarlanabilir).")
    args = parser.parse_args(argv)
    try:
        report = review(SherpaOnnxConfig.from_env(), positive=args.positive, negative=args.negative)
    except WakeReviewError as exc:
        # Only input validation messages chosen above; never print native audio or file paths.
        parser.exit(2, f"{exc}\n")
    except (OSError, ImportError, ValueError, RuntimeError):
        parser.exit(2, "Yerel Sherpa modeli açılamadı veya tekrar okunamadı.\n")
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
