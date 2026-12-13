"""Install and start pinned AURA application pairs in a private Linux prefix."""
from __future__ import annotations

import fcntl
import hmac
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))

import oci_a1_candidate as paired
from oci_a1_candidate_rehearse import _extract, _snapshot
from oci_a1_device_state import checked_dir, private_directory, publish
from oci_a1_source_bundle import COMMIT, SHA256
from oci_a1_verify_stage import verify
import oci_a1_launch_pair as launch
from gateway import _unique_pairs, load_stock

ACTIVE = "active.json"
RELEASES = "releases"
SCHEMA = "aura.pinned-pair-prefix.v1"


def identity(commit, digest):
    if not COMMIT.fullmatch(commit) or not SHA256.fullmatch(digest):
        raise launch.LaunchBlocked("Tam Git commit’i ve bağımsız paket SHA-256 özeti gerekli.")
    return {"schema": SCHEMA, "commit": commit, "index_sha256": digest}


def active(prefix_fd):
    fd = os.open(ACTIVE, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=prefix_fd)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        if (info.st_uid != os.getuid() or not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
            raise launch.LaunchBlocked("Özel ve tek bağlantılı etkin sürüm kaydı gerekli.")
        raw = source.read(1025)
    if len(raw) > 1024:
        raise launch.LaunchBlocked("Etkin sürüm kaydı geçersiz.")
    value = json.loads(raw, object_pairs_hook=_unique_pairs)
    if (not isinstance(value, dict) or set(value) != {"schema", "commit", "index_sha256"}
            or value["schema"] != SCHEMA or not all(isinstance(part, str) for part in value.values())):
        raise launch.LaunchBlocked("Etkin sürüm kaydı geçersiz.")
    return identity(value["commit"], value["index_sha256"])


def select(prefix, prefix_fd, chosen):
    # Private and atomic. Caller has exclusive prefix lock, or is writing an
    # unpublished brand-new prefix.
    fd, path = tempfile.mkstemp(dir=prefix, prefix=".active-")
    staged = Path(path).name
    try:
        with os.fdopen(fd, "wb") as file:
            body = json.dumps(chosen, sort_keys=True).encode("ascii") + b"\n"
            file.write(body)
            file.flush()
            os.fsync(file.fileno())
        os.replace(staged, ACTIVE, src_dir_fd=prefix_fd, dst_dir_fd=prefix_fd)
        os.fsync(prefix_fd)
    finally:
        try:
            os.unlink(staged, dir_fd=prefix_fd)
        except FileNotFoundError:
            pass


def release_name(chosen):
    return chosen["commit"] + "-" + chosen["index_sha256"]


def stage_proof(stage, report):
    with private_directory(stage):
        result = verify(stage, report["commit"], report["core"]["bundle_manifest_sha256"])
    if result["release_digest"] != report["core"]["release_digest"]:
        raise launch.LaunchBlocked("Kurulu Core sürüm özeti eşleşmiyor.")


def materialize(directory, release, chosen):
    verified = release / "packages"
    verified.mkdir(mode=0o700)
    report = _snapshot(directory, verified, chosen["commit"], chosen["index_sha256"])
    stage = release / "stage"
    _extract(verified / paired.CORE, stage)
    stage_proof(stage, report)
    load_stock(verified / paired.WEB, report["web"]["archive_sha256"], report["commit"])
    for path in verified.iterdir():
        path.chmod(0o600)
    # Flush data and directory entries before publishing a ready-to-start version.
    for current, _, files in os.walk(release, topdown=False, followlinks=False):
        for name in files:
            flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
            fd = os.open(Path(current) / name, flags)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        fd = os.open(current, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def installed(prefix, chosen):
    release = prefix / RELEASES / release_name(chosen)
    packages = release / "packages"
    with private_directory(release), private_directory(packages):
        report = paired._verify(packages, chosen["commit"], chosen["index_sha256"])
    stage, web = release / "stage", packages / paired.WEB
    stage_proof(stage, report)
    return stage, web, report


def prefix_lock(prefix_fd, mode):
    try:
        fcntl.flock(prefix_fd, mode | fcntl.LOCK_NB)
    except BlockingIOError:
        raise launch.LaunchBlocked("Başka bir sürüm işlemi sürüyor; tamamlanınca tekrar dene.") from None


def install(args, chosen):
    prefix = args.prefix.absolute()
    parent = checked_dir(prefix.parent)
    if (prefix.exists() or prefix.is_symlink() or not prefix.name
            or prefix.is_relative_to(args.directory.resolve(strict=True))):
        raise launch.LaunchBlocked("Kurulum hedefi paket dışında, henüz var olmayan özel bir yol olmalı.")
    with private_directory(parent) as parent_fd:
        with tempfile.TemporaryDirectory(prefix=".aura-pair-install-", dir=parent) as scratch:
            staged = Path(scratch)
            releases = staged / RELEASES
            releases.mkdir(mode=0o700)
            release = releases / release_name(chosen)
            release.mkdir(mode=0o700)
            materialize(args.directory, release, chosen)
            with private_directory(releases) as directory:
                os.fsync(directory)
            with private_directory(staged) as fd:
                select(staged, fd, chosen)
            publish(staged.name, prefix.name, parent_fd)
            os.fsync(parent_fd)
    return 0


def manage(args):
    chosen = identity(args.commit, args.index_sha256) if args.action in {"install", "add", "activate"} else None
    if args.action == "install":
        install(args, chosen)
        return summarize("installed", chosen)
    prefix = checked_dir(args.prefix)
    with private_directory(prefix) as prefix_fd:
        prefix_lock(prefix_fd, fcntl.LOCK_EX if args.action in {"add", "activate"} else fcntl.LOCK_SH)
        with os.scandir(prefix_fd) as records:
            names = []
            for entry in records:
                names.append(entry.name)
                if len(names) > 2:
                    break
        if set(names) != {ACTIVE, RELEASES}:
            raise launch.LaunchBlocked("Bu dizin temiz, yönetilen bir AURA kurulum dizini değil.")
        previous = active(prefix_fd)
        releases = prefix / RELEASES
        with private_directory(releases) as directory:
            if args.action == "add":
                installed(prefix, previous)
                target = releases / release_name(chosen)
                if target.exists() or target.is_symlink():
                    raise launch.LaunchBlocked("Bu paket zaten kurulu. Var olan sürümün üzerine yazılmaz.")
                if prefix.is_relative_to(args.directory.resolve(strict=True)):
                    raise launch.LaunchBlocked("Kaynak paket kurulum dizinini içeremez.")
                with tempfile.TemporaryDirectory(prefix=".aura-release-", dir=releases) as scratch:
                    staged = Path(scratch)
                    materialize(args.directory, staged, chosen)
                    publish(staged.name, target.name, directory)
                    os.fsync(directory)
                return summarize("added_not_active", chosen)
            if args.action == "activate":
                if not SHA256.fullmatch(args.expect_active) or not hmac.compare_digest(
                    previous["index_sha256"], args.expect_active,
                ):
                    raise launch.LaunchBlocked("Etkin paket beklenen sürüm değil. Durumu yeniden kontrol et.")
                installed(prefix, chosen)
                select(prefix, prefix_fd, chosen)
                return summarize("selected_for_next_start", chosen)
            if args.action == "start" and (not SHA256.fullmatch(args.index_sha256)
                    or not hmac.compare_digest(previous["index_sha256"], args.index_sha256)):
                raise launch.LaunchBlocked("Etkin paket güvenilen başlangıç özetiyle eşleşmiyor.")
            stage, web, report = installed(prefix, previous)
            if args.action == "status":
                return summarize("selected_verified_runtime_not_checked", previous)
    for name in ("cert", "tls_key", "devices", "trust_ca", "saved_chat_dir", "tasks_dir", "accept_device_key_file"):
        value = getattr(args, name)
        if value is not None and value.resolve(strict=True).is_relative_to(prefix):
            raise launch.LaunchBlocked("TLS, oturum ve veri dosyaları kurulum dizini dışında olmalı.")
    args.commit = previous["commit"]
    return launch.run(args, staged_pair=(stage, web, report))


def summarize(status, chosen):
    print(json.dumps({**chosen, "status": status, "scope": "private_local_application_release_only"},
                     sort_keys=True), flush=True)
    return 0


def main():
    root = launch.Parser(description=__doc__)
    commands = root.add_subparsers(dest="action", required=True)
    for name in ("install", "add", "activate", "status", "start"):
        command = commands.add_parser(name)
        command.add_argument("--prefix", type=Path, required=True)
        if name in {"install", "add"}:
            command.add_argument("--directory", type=Path, required=True)
        if name in {"install", "add", "activate"}:
            command.add_argument("--commit", required=True)
        if name != "status":
            command.add_argument("--index-sha256", required=True)
        if name == "activate":
            command.add_argument("--expect-active", required=True)
        if name == "start":
            launch.runtime_options(command)
    args = root.parse_args()
    if sys.platform != "linux" or getattr(args, "timeout", 30) > 120:
        root.error("Linux/time")
    return launch.guarded(lambda: manage(args))


if __name__ == "__main__":
    sys.exit(main())
