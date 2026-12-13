"""Read-only verification of the OCI A1 source staging tree before uv or root."""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import stat
import sys
from typing import BinaryIO

from oci_a1_source_bundle import (
    BUNDLE_MANIFEST, COMMIT, CORE_PREFIX, GPU_EXCHANGE, HTTPS_CHAT, MAX_BYTES, MAX_PATHS,
    OPTIONAL, PAIRED_VOICE, PREVIEW, REQUIRED, RUNTIME_RESOURCES, SHA256, _safe_path,
)

MAX_METADATA_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 32


class StageBlocked(ValueError):
    """Fixed reason or identity of an expected package member, never contents."""


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise StageBlocked("Belgede yinelenen alan var.")
        result[key] = value
    return result


def _metadata(raw: bytes, expected_commit: str, expected_digest: str) -> tuple[dict[str, tuple[str, int]], str]:
    if not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), expected_digest):
        raise StageBlocked("Hazırlık belgesi özeti güvenilen kayıtla eşleşmiyor.")
    try:
        doc = json.loads(raw, object_pairs_hook=_unique_pairs)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise StageBlocked("Hazırlık belgesi geçersiz.") from exc
    if not isinstance(doc, dict) or set(doc) != {
        "schema", "commit", "release_digest", "scope", "empty_runtime_directories", "files",
    }:
        raise StageBlocked("Hazırlık belgesi şemaya uymuyor.")
    if doc["schema"] != "aura-oci-a1-source-bundle.v1" or doc["scope"] != "source_only_no_dependencies_or_install":
        raise StageBlocked("Belge bir OCI A1 kaynak paketi tanımlamıyor.")
    if doc["commit"] != expected_commit:
        raise StageBlocked("Paketin commit kimliği güvenilen kayıtla eşleşmiyor.")
    release = doc["release_digest"]
    if (not isinstance(release, str) or not release.startswith("sha256:")
            or not SHA256.fullmatch(release[7:]) or doc["empty_runtime_directories"] != ["test-data"]):
        raise StageBlocked("Paketin sürüm özeti veya boş dizin tanımı geçersiz.")
    records = doc["files"]
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_PATHS:
        raise StageBlocked("Paketin dosya listesi sınırların dışında.")
    files: dict[str, tuple[str, int]] = {}
    seen: set[str] = set()
    for entry in records:
        if not isinstance(entry, dict) or set(entry) != {"path", "sha256", "mode"}:
            raise StageBlocked("Paketin dosya kaydı geçersiz.")
        path, digest, mode = entry["path"], entry["sha256"], entry["mode"]
        if (not isinstance(path, str) or not _safe_path(path) or path.count("/") >= MAX_DEPTH
                or path.lower() in seen or not isinstance(digest, str) or not SHA256.fullmatch(digest)
                or mode not in ("0644", "0755")):
            raise StageBlocked("Paketin dosya kimliği veya kipi geçersiz.")
        rel = path.removeprefix(CORE_PREFIX)
        allowed = REQUIRED | OPTIONAL | PREVIEW | HTTPS_CHAT | GPU_EXCHANGE | PAIRED_VOICE | {"core/deployment/oci/oci_a1_web_bundle.py"}
        if path not in allowed and (
            path == rel or any(part.startswith(".") for part in rel.split("/"))
            or (not rel.endswith(".py") and rel not in RUNTIME_RESOURCES)
        ):
            raise StageBlocked("Belge izin listesi dışında bir dosya tanımlıyor.")
        files[path] = (digest, int(mode, 8))
        seen.add(path.lower())
    if not REQUIRED.issubset(files) or CORE_PREFIX + "__main__.py" not in files:
        raise StageBlocked("Paket zorunlu çalışma zamanı dosyalarını içermiyor.")
    if PREVIEW.intersection(files) and not PREVIEW.issubset(files):
        raise StageBlocked("Yerel sohbet önizlemesinin dosya grubu eksik.")
    if HTTPS_CHAT.intersection(files) and not HTTPS_CHAT.issubset(files):
        raise StageBlocked("Yerel HTTPS sohbetinin dosya grubu eksik.")
    if GPU_EXCHANGE.intersection(files) and not GPU_EXCHANGE.issubset(files):
        raise StageBlocked("Yerel GPU iş kanalının dosya grubu eksik.")
    if PAIRED_VOICE.intersection(files) and not PAIRED_VOICE.issubset(files):
        raise StageBlocked("Yerel Piper cihaz sesi kaynak grubu eksik.")
    return files, release


def _dir_flags() -> int:
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def _open_stage(stage: Path) -> int:
    if sys.platform != "linux":
        raise StageBlocked("Hazırlık doğrulaması Linux üzerinde çalıştırılmalı.")
    path = stage.absolute()
    if len(path.parts) < 2 or ".." in path.parts or path.anchor != "/":
        raise StageBlocked("Hazırlık dizini yolu geçersiz.")
    fd = os.open("/", _dir_flags())
    try:
        for component in path.parts[1:]:
            next_fd = os.open(component, _dir_flags(), dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _regular_file(fd: int, name: str, path: str, mode: int, limit: int) -> tuple[BinaryIO, os.stat_result]:
    before = os.stat(name, dir_fd=fd, follow_symlinks=False)
    if not (stat.S_ISREG(before.st_mode) and before.st_nlink == 1
            and stat.S_IMODE(before.st_mode) == mode):
        raise StageBlocked(f"Normal, tek bağlantılı dosya veya dosya kipi bekleniyordu: {path}")
    if not 0 <= before.st_size <= limit:
        raise StageBlocked(f"Dosya boyutu sınırı aşıyor: {path}")
    opened = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    try:
        if _identity(os.fstat(opened)) != _identity(before):
            raise StageBlocked(f"Dosya doğrulama sırasında değişti: {path}")
        return os.fdopen(opened, "rb"), before
    except BaseException:
        os.close(opened)
        raise


def _read_manifest(fd: int) -> bytes:
    stream, before = _regular_file(fd, BUNDLE_MANIFEST, BUNDLE_MANIFEST, 0o644, MAX_METADATA_BYTES)
    with stream:
        raw = stream.read(MAX_METADATA_BYTES + 1)
        if len(raw) != before.st_size or _identity(os.fstat(stream.fileno())) != _identity(before):
            raise StageBlocked("Paket belgesi doğrulama sırasında değişti.")
        return raw


def _verify_file(fd: int, name: str, path: str, identity: tuple[str, int], byte_budget: int) -> int:
    digest, mode = identity
    stream, before = _regular_file(fd, name, path, mode, byte_budget)
    with stream:
        value = hashlib.sha256()
        size = 0
        while chunk := stream.read(1024 * 1024):
            size += len(chunk)
            if size > before.st_size:
                raise StageBlocked(f"Dosya doğrulama sırasında büyüdü: {path}")
            value.update(chunk)
        if size != before.st_size or _identity(os.fstat(stream.fileno())) != _identity(before):
            raise StageBlocked(f"Dosya doğrulama sırasında değişti: {path}")
        if not hmac.compare_digest(value.hexdigest(), digest):
            raise StageBlocked(f"Dosya özeti pakete uymuyor: {path}")
    return size


def _children(files: dict[str, tuple[str, int]]) -> dict[str, set[str]]:
    children: dict[str, set[str]] = {"": {BUNDLE_MANIFEST, "test-data"}, "test-data": set()}
    for path in files:
        base = ""
        for part in path.split("/"):
            children.setdefault(base, set()).add(part)
            base = f"{base}/{part}" if base else part
    if files.keys() & children.keys():
        raise StageBlocked("Paket aynı yolu dosya ve dizin olarak tanımlıyor.")
    return children


def _verify_tree(root: int, files: dict[str, tuple[str, int]]) -> int:
    children = _children(files)
    remaining = MAX_BYTES

    def walk(fd: int, relative: str) -> None:
        nonlocal remaining
        initial = os.fstat(fd)
        if stat.S_IMODE(initial.st_mode) & 0o7022:
            raise StageBlocked("Hazırlık dizini gruba/diğerlerine yazılabilir veya özel kipli.")
        expected = children[relative].copy()
        with os.scandir(fd) as iterator:
            for entry in iterator:
                name = entry.name
                if name not in expected:
                    raise StageBlocked("Hazırlık dizininde paket dışı dosya veya dizin var.")
                expected.remove(name)
                path = f"{relative}/{name}" if relative else name
                if path in children:
                    child = os.open(name, _dir_flags(), dir_fd=fd)
                    try:
                        walk(child, path)
                    finally:
                        os.close(child)
                elif path != BUNDLE_MANIFEST:
                    remaining -= _verify_file(fd, name, path, files[path], remaining)
        if expected or _identity(os.fstat(fd)) != _identity(initial):
            raise StageBlocked("Hazırlık dizininde eksik dosya var veya doğrulama sırasında değişti.")

    walk(root, "")
    return MAX_BYTES - remaining


def verify(stage: Path, expected_commit: str, expected_digest: str) -> dict[str, object]:
    if not COMMIT.fullmatch(expected_commit) or not SHA256.fullmatch(expected_digest):
        raise StageBlocked("Güvenilen tam commit ve 64 basamaklı belge özeti gerekli.")
    root = _open_stage(stage)
    try:
        raw = _read_manifest(root)
        files, release = _metadata(raw, expected_commit, expected_digest)
        size = _verify_tree(root, files)
        # Re-read the pinned metadata after walking; changes during preparation
        # are not a supported operating mode.
        if not hmac.compare_digest(hashlib.sha256(_read_manifest(root)).hexdigest(), expected_digest):
            raise StageBlocked("Paket belgesi doğrulama sırasında değişti.")
    finally:
        os.close(root)
    return {
        "status": "a1_source_stage_verified", "scope": "read_only_before_dependency_install",
        "commit": expected_commit, "release_digest": release,
        "bundle_manifest_sha256": expected_digest, "file_count": len(files), "source_bytes": size,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="OCI A1 kaynak hazırlık dizinini değiştirmeden doğrula.")
    parser.add_argument("--stage-dir", required=True, type=Path)
    parser.add_argument("--commit", required=True, help="Güvenilen tam Git commit kimliği")
    parser.add_argument("--bundle-manifest-sha256", required=True, help="Ayrı güvenilir kayıttan belge özeti")
    args = parser.parse_args()
    try:
        report = verify(args.stage_dir, args.commit, args.bundle_manifest_sha256)
    except StageBlocked as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}, ensure_ascii=False))
        return 1
    except OSError:
        print(json.dumps({"status": "blocked", "reason": "Hazırlık yolu yok, bağlantılı veya güvenle okunamadı."}, ensure_ascii=False))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
