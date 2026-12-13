"""Offline screening of a pinned Model Factory single-file GGUF candidate."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
from typing import BinaryIO

# llama.cpp include/llama.h: LLAMA_FTYPE_ values, not tensor-type values.
QUANTS = {"Q4_K_M": 15, "Q5_K_M": 17}
SCALARS = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1,
           10: 8, 11: 8, 12: 8}
METADATA_LIMIT = 256 * 1024**2
FILE_LIMIT = 16 * 1024**3
ARRAY_LIMIT = 500_000
CHUNK = 1024**2
SHA256 = re.compile(r"[0-9a-f]{64}", re.ASCII)


class Invalid(ValueError):
    """Fixed diagnostic that never includes local file or metadata strings."""


class Prefix:
    def __init__(self, stream: BinaryIO, size: int):
        self.stream = stream
        self.end = min(size, METADATA_LIMIT)

    def range(self, count: int) -> None:
        if not 0 <= count <= self.end - self.stream.tell():
            raise Invalid("GGUF başlığı eksik veya sınırı aşıyor.")

    def take(self, count: int) -> bytes:
        self.range(count)
        data = self.stream.read(count)
        if len(data) != count:
            raise Invalid("GGUF başlığı eksik.")
        return data

    def skip(self, count: int) -> None:
        self.range(count)
        self.stream.seek(count, os.SEEK_CUR)

    def uint(self, size: int) -> int:
        return int.from_bytes(self.take(size), "little")

    def string(self, limit: int) -> bytes:
        count = self.uint(8)
        if not 0 < count <= limit:
            raise Invalid("GGUF anahtarı veya profil değeri geçersiz.")
        return self.take(count)

    def skip_strings(self, count: int) -> None:
        for _ in range(count):
            self.skip(self.uint(8))

    def skip_value(self, kind: int) -> None:
        if kind in SCALARS:
            self.skip(SCALARS[kind])
        elif kind == 8:
            self.skip_strings(1)
        elif kind == 9:
            sub, count = self.uint(4), self.uint(8)
            if count > ARRAY_LIMIT:
                raise Invalid("GGUF dizisi sınırı aşıyor.")
            if sub in SCALARS:
                self.skip(count * SCALARS[sub])
            elif sub == 8:
                self.skip_strings(count)
            else:
                raise Invalid("GGUF dizi türü desteklenmiyor.")
        else:
            raise Invalid("GGUF değer türü desteklenmiyor.")


def profile(stream: BinaryIO, size: int, quant: str) -> dict:
    header = Prefix(stream, size)
    if header.take(4) != b"GGUF" or header.uint(4) != 3:
        raise Invalid("Yalnız küçük uçlu GGUF v3 destekleniyor.")
    tensors, keys = header.uint(8), header.uint(8)
    if not 1 <= tensors <= 20_000 or not 1 <= keys <= 4096:
        raise Invalid("GGUF anahtar veya tensör sayısı sınır dışında.")
    seen: set[bytes] = set()
    required: dict[bytes, bytes | int] = {}
    for _ in range(keys):
        key = header.string(256)
        if key in seen:
            raise Invalid("GGUF üstverisinde tekrarlı anahtar var.")
        seen.add(key)
        kind = header.uint(4)
        if key.startswith(b"split."):
            raise Invalid("Bölümlü GGUF geçerli bir tek dosya adayı değil.")
        if key == b"general.architecture":
            if kind != 8:
                raise Invalid("GGUF mimari alanının türü geçersiz.")
            required[key] = header.string(32)
        elif key in {b"general.file_type", b"general.alignment"}:
            if kind != 4:
                raise Invalid("GGUF sayısal profil alanının türü geçersiz.")
            required[key] = header.uint(4)
        else:
            header.skip_value(kind)
    if required.get(b"general.architecture") != b"qwen3":
        raise Invalid("GGUF mimarisi qwen3 değil.")
    if required.get(b"general.file_type") != QUANTS[quant]:
        raise Invalid("GGUF kuantizasyon etiketi beklenen adayla eşleşmiyor.")
    alignment = int(required.get(b"general.alignment", 32))
    if not 1 <= alignment <= 4096 or alignment & (alignment - 1):
        raise Invalid("GGUF hizalama değeri geçersiz.")
    offsets = set()
    names = set()
    for _ in range(tensors):
        name = header.string(256)
        dims = header.uint(4)
        if name in names or not 1 <= dims <= 4:
            raise Invalid("GGUF tensör dizini geçersiz.")
        names.add(name)
        if not all(0 < header.uint(8) <= 2**40 for _ in range(dims)):
            raise Invalid("GGUF tensör boyutu geçersiz.")
        header.uint(4)  # Tensor type/payload validation belongs to the actual loader.
        offset = header.uint(8)
        if offset % alignment or offset in offsets:
            raise Invalid("GGUF tensör hizalaması geçersiz.")
        offsets.add(offset)
    data_start = (stream.tell() + alignment - 1) & ~(alignment - 1)
    if min(offsets) != 0 or data_start + max(offsets) >= size:
        raise Invalid("GGUF tensör verisi eksik veya sınır dışında.")
    return {"architecture": "qwen3", "quantization_label": quant, "tensor_count": tensors}


def inspect(path: Path, sha: str, quant: str, max_mib: int) -> dict:
    if path.suffix.lower() != ".gguf" or path.is_symlink() or not SHA256.fullmatch(sha):
        raise Invalid("Doğrudan .gguf dosyası ve 64 haneli SHA-256 gerekli.")
    # Reject pipes before opening, and take a regular non-following descriptor on Linux/WSL.
    entry = path.lstat()
    budget = min(max_mib * 1024**2, FILE_LIMIT)
    if not stat.S_ISREG(entry.st_mode) or not 24 < entry.st_size <= budget:
        raise Invalid("GGUF dosyasının türü veya boyutu sınır dışında.")
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as stream:
        first = os.fstat(stream.fileno())
        def stamp(info: os.stat_result) -> tuple:
            return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
        if not stat.S_ISREG(first.st_mode) or stamp(first) != stamp(entry):
            raise Invalid("GGUF dosyası açılırken değişti.")
        report = profile(stream, first.st_size, quant)
        stream.seek(0)
        digest = hashlib.sha256()
        remaining = first.st_size
        while remaining:
            block = stream.read(min(remaining, CHUNK))
            if not block:
                raise Invalid("GGUF dosyası okunurken değişti.")
            remaining -= len(block)
            digest.update(block)
        if stream.read(1) or stamp(first) != stamp(os.fstat(stream.fileno())):
            raise Invalid("GGUF dosyası okunurken değişti.")
    if not hmac.compare_digest(digest.hexdigest(), sha):
        raise Invalid("GGUF SHA-256 değeri eşleşmiyor.")
    return {"status": "verified_candidate_metadata", "scope": "metadata_and_digest_only",
            "bytes": first.st_size, "sha256": sha, "gguf_version": 3, **report}


def main() -> int:
    parser = argparse.ArgumentParser(description="Salt okunur Model Factory GGUF aday ön kontrolü")
    parser.add_argument("--gguf", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--quantization", choices=QUANTS, required=True)
    parser.add_argument("--max-mib", type=int, default=6144)
    args = parser.parse_args()
    if not 1 <= args.max_mib <= FILE_LIMIT // 1024**2:
        parser.error("--max-mib 1–16384 aralığında olmalı.")
    try:
        report = inspect(args.gguf, args.sha256, args.quantization, args.max_mib)
    except Invalid as exc:
        parser.exit(2, f"{exc}\n")
    except (AttributeError, OSError, OverflowError):
        parser.exit(2, "GGUF dosyasını Linux/WSL ortamında güvenli biçimde okuyamadım.\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
