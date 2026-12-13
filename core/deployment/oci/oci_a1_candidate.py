"""Build or verify both AURA A1 candidate artifacts from the same commit."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
from zipfile import BadZipFile

import oci_a1_source_bundle as core
import oci_a1_web_bundle as web

INDEX = "AURA-A1-CANDIDATE.json"
CORE = "AURA-A1-CORE.tar.gz"
WEB = "AURA-A1-WEB.zip"
SCHEMA = "aura.oci-a1-candidate.v1"
SCOPE = "core_source_and_disconnected_static_web_no_install"
ARCHIVE_LIMIT = 70 * 1024 * 1024
INDEX_LIMIT = 8192


def _read_regular(path: Path, limit: int, *, keep: bool = False) -> tuple[str, bytes]:
    """Hash a bounded open file; never follow a link or block on a FIFO."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= limit:
            raise ValueError("Aday dosyası türü veya boyutu geçersiz.")
        digest = hashlib.sha256()
        payload = bytearray()
        remaining = info.st_size
        while remaining:
            chunk = stream.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise ValueError("Aday dosyası okunurken boyutu değişti.")
            remaining -= len(chunk)
            digest.update(chunk)
            if keep:
                payload.extend(chunk)
        if stream.read(1):
            raise ValueError("Aday dosyası okunurken boyutu değişti.")
        return digest.hexdigest(), bytes(payload)


def _verify(directory: Path, commit: str, expected_index: str) -> dict:
    if (not core.COMMIT.fullmatch(commit) or not core.SHA256.fullmatch(expected_index)
            or directory.is_symlink() or not directory.is_dir()):
        raise ValueError("Tam commit, SHA-256 ve bağlantı olmayan aday dizini gerekli.")
    # Do not enumerate an arbitrarily large directory or print arbitrary names.
    with os.scandir(directory) as entries:
        found = set()
        for entry in entries:
            if entry.name not in {INDEX, CORE, WEB}:
                raise ValueError("Aday dizininde beklenmeyen dosya var.")
            found.add(entry.name)
    if found != {INDEX, CORE, WEB}:
        raise ValueError("Aday dizinindeki dosya seti eksik.")
    actual, raw = _read_regular(directory / INDEX, INDEX_LIMIT, keep=True)
    if actual != expected_index:
        raise ValueError("Beklenen aday dizini SHA-256 özeti eşleşmiyor.")
    index = json.loads(raw)
    if (not isinstance(index, dict) or set(index) != {
        "schema", "commit", "scope", "core", "web",
    } or index.get("schema") != SCHEMA or index.get("scope") != SCOPE
            or index.get("commit") != commit):
        raise ValueError("Aday bildirimi veya commit eşleşmiyor.")
    for key, name, metadata in (
        ("core", CORE, {"bundle_manifest_sha256", "release_digest"}),
        ("web", WEB, {"backend"}),
    ):
        detail = index.get(key)
        if (not isinstance(detail, dict) or set(detail) != {"archive_sha256", "name"} | metadata
                or detail.get("name") != name):
            raise ValueError("Aday dosya kaydı geçersiz.")
        expected = detail.get("archive_sha256")
        if (not isinstance(expected, str) or not core.SHA256.fullmatch(expected)
                or _read_regular(directory / name, ARCHIVE_LIMIT)[0] != expected):
            raise ValueError(f"{name} için SHA-256 özeti eşleşmiyor.")
    state = index["core"]
    release = state.get("release_digest")
    manifest = state.get("bundle_manifest_sha256")
    if (not isinstance(release, str) or not release.startswith("sha256:")
            or not core.SHA256.fullmatch(release[7:])
            or not isinstance(manifest, str) or not core.SHA256.fullmatch(manifest)
            or index["web"].get("backend") != "not-connected"):
        raise ValueError("Aday kapsamı veya Core belge özeti geçersiz.")
    return {"status": "verified", "index_sha256": actual, **index}


def build(repo: Path, commit: str, output: Path, npm_cache: Path | None) -> dict:
    if os.path.lexists(output):
        raise ValueError("Aday dizini zaten var; üzerine yazılmadı.")
    with tempfile.TemporaryDirectory(prefix=".aura-a1-candidate-", dir=output.parent) as temp:
        stage = Path(temp)
        core_report = core.build(repo, commit, stage / CORE)
        web_sha = web.build(repo, commit, stage / WEB, npm_cache)
        web.read_bundle(stage / WEB)
        index = {
            "schema": SCHEMA, "commit": commit, "scope": SCOPE,
            "core": {"name": CORE, **{key: core_report[key] for key in
                     ("archive_sha256", "bundle_manifest_sha256", "release_digest")}},
            "web": {"name": WEB, "archive_sha256": web_sha, "backend": "not-connected"},
        }
        raw = (json.dumps(index, ensure_ascii=True, sort_keys=True, indent=2) + "\n").encode("ascii")
        (stage / INDEX).write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        report = _verify(stage, commit, digest)
        # mkdir reserves a new target without clobbering. Index last is the
        # completion marker; interrupted partial directories cannot verify.
        output.mkdir(mode=0o700)
        published = []
        try:
            for name in (CORE, WEB, INDEX):
                os.link(stage / name, output / name)
                published.append(name)
        except OSError:
            for name in published:
                (output / name).unlink(missing_ok=True)
            output.rmdir()
            raise
        return {**report, "status": "built"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Aynı commit'ten AURA Core ve statik web adayı")
    actions = parser.add_subparsers(dest="action", required=True)
    make = actions.add_parser("build")
    make.add_argument("--repo", type=Path, default=core.ROOT)
    make.add_argument("--output-dir", type=Path, required=True)
    make.add_argument("--npm-cache", type=Path)
    verify = actions.add_parser("verify")
    verify.add_argument("--directory", type=Path, required=True)
    verify.add_argument("--index-sha256", required=True)
    for action in (make, verify):
        action.add_argument("--commit", required=True)
    args = parser.parse_args()
    try:
        if args.action == "build":
            report = build(args.repo, args.commit, args.output_dir,
                           args.npm_cache.resolve() if args.npm_cache else None)
        else:
            report = _verify(args.directory, args.commit, args.index_sha256)
    except core.BundleError as error:
        parser.exit(2, f"AURA aday paketi: {error}\n")
    except (OSError, ValueError, RecursionError, BadZipFile, subprocess.SubprocessError):
        parser.exit(2, "AURA aday paketi oluşturulamadı veya doğrulanamadı. "
                    "Commit, SHA-256, dosya seti ve izinleri kontrol edin.\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
