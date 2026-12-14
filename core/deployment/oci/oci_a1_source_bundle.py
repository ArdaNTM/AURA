"""Prepare a deterministic, source-only OCI A1 archive from an exact Git commit."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[3]
LOCK = "release-manifest.final.json"
BUNDLE_MANIFEST = "AURA-OCI-BUNDLE.json"
CORE_PREFIX = "core/src/aura_core/"
OCI_PREFIX = "core/deployment/oci/"
MAX_PATHS = 4096
MAX_BYTES = 64 * 1024 * 1024
COMMIT = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
SAFE_PATH = re.compile(r"[A-Za-z0-9_.\-/]+")
RUNTIME_RESOURCES = {
    "application/feature_index.json",
    "evolution/owner_enroll.html", "evolution/owner_enroll.js",
    "evolution/owner_review.css", "evolution/owner_review.html", "evolution/owner_review.js",
    "mcp/drafts/README.md", "mcp/dynamic_tools/README.md",
}
REQUIRED = {
    "core/pyproject.toml",
    "core/uv.lock",
    "core/scripts/local_research_mcp.py",
    "core/scripts/aura_local_filesystem_mcp.py",
    "core/scripts/kokoro_tts_mcp.py",
    "scripts/aura_device_chat.py",
    *(OCI_PREFIX + name for name in (
        "README.tr.md", "aura-a1-install.sh", "aura-core-a1.service",
        "core-a1.env.example", "oci_a1_host.py", "oci_a1_state.py",
        "oci_a1_verify_install.py", "oci_core_probe.py",
    )),
}
OPTIONAL = {OCI_PREFIX + name for name in (
    "oci_a1_source_bundle.py", "oci_a1_verify_stage.py", "oci_a1_verify_runtime.py",
    "oci_a1_device_state.py",
)}


# Fixed, all-or-none helper set. No test provider, assets outside this list,
# model weights or service setup are added. Older source commits stay valid.
PREVIEW = {"scripts/local_chat_demo/" + name for name in (
    "preview.py", "local_http.py", "preview.html", "demo.css", "demo.js",
)}


HTTPS_CHAT = {"scripts/https_chat/" + name for name in (
    "gateway.py", "index.html", "chat.js", "README.tr.md",
)}


# Explicit operator tools, not installed or started as part of A1 startup.
GPU_EXCHANGE = {"scripts/" + name for name in (
    "local_gpu_exchange.py", "local_gpu_handoff.py", "local_gpu_worker.py",
)}


PAIRED_VOICE = {CORE_PREFIX + "application/paired_device_voice.py", "core/scripts/piper_tts_mcp.py"}


class BundleError(ValueError):
    """Report a safe packaging error without exposing file contents."""


@dataclass(frozen=True)
class GitEntry:
    mode: str
    object_id: str
    size: int


def _git(repo: Path, *args: str, data: bytes = b"") -> bytes:
    # Packaging must use the operator's selected repository, not a redirected
    # index/object store inherited from another Git invocation.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"
    try:
        return subprocess.run(
            ["git", "--no-replace-objects", "-C", str(repo), *args],
            input=data, capture_output=True, check=True, timeout=30, env=env,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise BundleError("Git nesneleri yerelden okunamadı.") from exc


def _safe_path(value: str) -> bool:
    return bool(SAFE_PATH.fullmatch(value)) and all(
        part not in {"", ".", ".."} for part in value.split("/")
    )


def _tree(repo: Path, commit: str) -> dict[str, GitEntry]:
    if not COMMIT.fullmatch(commit):
        raise BundleError("--commit tam 40 haneli küçük harfli Git kimliği olmalı.")
    if _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").strip() != commit.encode():
        raise BundleError("Kimlik doğrudan bir Git commit nesnesi değil.")
    result: dict[str, GitEntry] = {}
    listing = _git(repo, "ls-tree", "-r", "-l", "-z", "--full-tree", commit)
    for record in listing.split(b"\0"):
        if not record:
            continue
        header, path = record.split(b"\t", 1)
        mode, kind, object_id, size = header.decode("ascii").split()
        result[path.decode("utf-8", "surrogateescape")] = GitEntry(
            mode, object_id, int(size) if kind == "blob" else -1,
        )
    return result


def _normal_entry(entries: dict[str, GitEntry], path: str) -> GitEntry:
    entry = entries.get(path)
    if entry is None or entry.mode not in {"100644", "100755"}:
        raise BundleError(f"Git ağacında normal kilitli dosya eksik: {path}")
    if not COMMIT.fullmatch(entry.object_id) or not 0 <= entry.size <= MAX_BYTES:
        raise BundleError("Git dosya nesnesi sınırların dışında.")
    return entry


def _blobs(repo: Path, entries: dict[str, GitEntry], paths: list[str]) -> dict[str, bytes]:
    requested = [_normal_entry(entries, path) for path in paths]
    if len(paths) > MAX_PATHS or sum(entry.size for entry in requested) > MAX_BYTES:
        raise BundleError("Kilitli kaynak dosya sayısı veya toplam boyutu sınırı aşıyor.")
    raw = _git(repo, "cat-file", "--batch",
               data="".join(entry.object_id + "\n" for entry in requested).encode("ascii"))
    stream = io.BytesIO(raw)
    result: dict[str, bytes] = {}
    for path, entry in zip(paths, requested, strict=True):
        expected = f"{entry.object_id} blob {entry.size}\n".encode("ascii")
        if stream.readline() != expected:
            raise BundleError("Git dosya nesnesi beklenen tür veya boyutta değil.")
        content = stream.read(entry.size)
        if len(content) != entry.size or stream.read(1) != b"\n":
            raise BundleError("Git dosya nesnesi eksik.")
        result[path] = content
    if stream.read(1):
        raise BundleError("Git nesne listesinde beklenmedik veri var.")
    return result


def _release_lock(raw: bytes) -> tuple[str, dict[str, str]]:
    try:
        doc = json.loads(raw)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise BundleError("Sürüm kilidi okunamadı.") from exc
    if not isinstance(doc, dict) or doc.get("algorithm") != "SHA-256":
        raise BundleError("SHA-256 sürüm kilidi gerekli.")
    records = doc.get("files")
    if not isinstance(records, list) or not 1 <= len(records) <= MAX_PATHS or doc.get("file_count") != len(records):
        raise BundleError("Sürüm kilidi dosya listesi geçersiz.")
    locked: dict[str, str] = {}
    seen: set[str] = set()
    for item in records:
        if not isinstance(item, dict):
            raise BundleError("Sürüm kilidi kaydı geçersiz.")
        path, digest = item.get("path"), item.get("sha256")
        if (not isinstance(path, str) or not _safe_path(path) or path.lower() in seen
                or not isinstance(digest, str) or not SHA256.fullmatch(digest)):
            raise BundleError("Sürüm kilidi dosya yolu veya özeti geçersiz.")
        locked[path] = digest
        seen.add(path.lower())
    identity = "".join(f"{path}\t{locked[path]}\n" for path in sorted(locked, key=str.lower))
    digest = "sha256:" + hashlib.sha256(identity.encode("ascii")).hexdigest()
    if digest != doc.get("release_digest"):
        raise BundleError("Sürüm kilidi birleşik özeti eşleşmiyor.")
    return digest, locked


def _selected_paths(entries: dict[str, GitEntry], locked: dict[str, str]) -> list[str]:
    preview = set()
    # Older commits carry development-only preview assets but have neither
    # the shared module nor a release-lock entry for any preview member.
    if "scripts/local_chat_demo/local_http.py" in entries or PREVIEW.intersection(locked):
        if not PREVIEW.issubset(entries) or not PREVIEW.issubset(locked):
            raise BundleError("Yerel sohbet önizlemesinin dosya grubu eksik.")
        preview = PREVIEW
    gateway = set()
    # Legacy branches contained the development gateway without shipping it.
    if HTTPS_CHAT.intersection(locked):
        if not HTTPS_CHAT.issubset(entries) or not HTTPS_CHAT.issubset(locked):
            raise BundleError("Yerel HTTPS sohbetinin dosya grubu eksik.")
        gateway = HTTPS_CHAT
    gpu_exchange = set()
    if GPU_EXCHANGE.intersection(locked):
        if not GPU_EXCHANGE.issubset(entries) or not GPU_EXCHANGE.issubset(locked):
            raise BundleError("Yerel GPU iş kanalının dosya grubu eksik.")
        gpu_exchange = GPU_EXCHANGE
    paths = REQUIRED | OPTIONAL.intersection(entries) | preview | gateway | gpu_exchange
    if gateway and "aura-ui/src/DeviceChat.tsx" in locked:
        paths.add(OCI_PREFIX + "oci_a1_web_bundle.py")
    if CORE_PREFIX + "application/paired_device_voice.py" in entries:
        if not PAIRED_VOICE.issubset(entries) or not PAIRED_VOICE.issubset(locked):
            raise BundleError("Yerel Piper cihaz sesi kaynak grubu eksik.")
        paths |= PAIRED_VOICE
    runtime = {path for path in entries if path.startswith(CORE_PREFIX)}
    if CORE_PREFIX + "__main__.py" not in runtime:
        raise BundleError("Temel AURA Core giriş dosyası eksik.")
    # Only current source/resource kinds are shippable. New kinds require an
    # explicit review rather than silently packaging or dropping private data.
    for path in runtime:
        rel = path.removeprefix(CORE_PREFIX)
        if (not _safe_path(path) or any(part.startswith(".") for part in rel.split("/"))
                or (not rel.endswith(".py") and rel not in RUNTIME_RESOURCES)):
            raise BundleError("Core kaynak ağacında izin listesi dışında dosya var.")
    paths |= runtime
    if not paths.issubset(locked):
        raise BundleError("Paketin kaynak dosyaları sürüm kilidinde tam değil.")
    return sorted(paths)


def _tar_member(archive: tarfile.TarFile, name: str, content: bytes, mode: int = 0o644) -> None:
    member = tarfile.TarInfo(name)
    member.size = len(content)
    member.mode = mode
    member.mtime = 0
    archive.addfile(member, io.BytesIO(content))


def build(repo: Path, commit: str, output: Path) -> dict[str, object]:
    if not output.name.endswith(".tar.gz"):
        raise BundleError("Çıktı adı .tar.gz ile bitmeli.")
    if os.path.lexists(output):
        raise BundleError("Çıktı zaten var; üzerine yazılmadı.")
    entries = _tree(repo, commit)
    lock_raw = _blobs(repo, entries, [LOCK])[LOCK]
    release_digest, locked = _release_lock(lock_raw)
    paths = _selected_paths(entries, locked)
    payload = _blobs(repo, entries, sorted(locked))
    for path, expected in locked.items():
        if hashlib.sha256(payload[path]).hexdigest() != expected:
            raise BundleError(f"Sürüm kilidi dosya özeti eşleşmiyor: {path}")
    mode = {path: 0o755 if entries[path].mode == "100755" else 0o644 for path in paths}
    inventory = {
        "schema": "aura-oci-a1-source-bundle.v1",
        "commit": commit,
        "release_digest": release_digest,
        "scope": "source_only_no_dependencies_or_install",
        "empty_runtime_directories": ["test-data"],
        "files": [{"path": path, "sha256": locked[path], "mode": f"{mode[path]:04o}"} for path in paths],
    }
    metadata = (json.dumps(inventory, ensure_ascii=True, sort_keys=True, indent=2) + "\n").encode("ascii")

    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent, prefix=".aura-a1-", delete=False) as handle:
            temporary = Path(handle.name)
            with gzip.GzipFile(fileobj=handle, filename="", mode="wb", mtime=0) as zipped:
                with tarfile.open(fileobj=zipped, mode="w", format=tarfile.PAX_FORMAT) as archive:
                    _tar_member(archive, BUNDLE_MANIFEST, metadata)
                    # The bounded filesystem provider requires this directory to
                    # exist at startup; never ship its repository fixture files.
                    empty = tarfile.TarInfo("test-data")
                    empty.type = tarfile.DIRTYPE
                    empty.mode = 0o755
                    archive.addfile(empty)
                    for path in paths:
                        _tar_member(archive, path, payload[path], mode[path])
            handle.flush()
            os.fsync(handle.fileno())
        with temporary.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        # Atomic publication on the same filesystem and no overwrite, even if
        # another process creates the destination while the archive is built.
        os.link(temporary, output)
    except FileExistsError as exc:
        raise BundleError("Çıktı zaten var; üzerine yazılmadı.") from exc
    except OSError as exc:
        raise BundleError("Paket güvenle yazılamadı; aynı dosya sisteminde yazılabilir hedef seç.") from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {
        "status": "a1_source_bundle_ready", "commit": commit, "release_digest": release_digest,
        "archive_sha256": digest, "bundle_manifest_sha256": hashlib.sha256(metadata).hexdigest(),
        "file_count": len(paths), "scope": inventory["scope"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Tam Git kimliğinden OCI A1 kaynak paketi hazırla.")
    parser.add_argument("--repo", type=Path, default=ROOT, help="Kaynak Git deposu")
    parser.add_argument("--commit", required=True, help="Tam 40 haneli commit kimliği")
    parser.add_argument("--output", required=True, type=Path, help="Henüz var olmayan .tar.gz dosyası")
    args = parser.parse_args()
    try:
        report = build(args.repo, args.commit, args.output)
    except BundleError as exc:
        print(json.dumps({"status": "blocked", "reason": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
