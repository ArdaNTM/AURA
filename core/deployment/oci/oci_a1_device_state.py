"""Offline byte-preserving backup and restore for AURA device task/chat stores."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
import ctypes
import fcntl
import hmac
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from oci_a1_verify_stage import _open_stage

# Use the exact same schema and no-follow file reading as the HTTPS application.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "https_chat"))
from gateway import DEVICE_KEY, _SERVICE_KEY, open_saved_dir, saved_decode, saved_raw

GROUPS = {"saved-chat": re.compile(r"[0-9a-f]{64}\.json"), "tasks": re.compile(r"tasks-[0-9a-f]{64}\.json")}
DOMAIN = b"aura-device-state-v1\0"
MAX_FILES = 256
MAX_BYTES = 32 * 1024 * 1024
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")


def checked_dir(path):
    path = path.absolute()
    if path.resolve(strict=True) != path:
        raise ValueError("Bağlantısız özel dizin gerekir.")
    return path


@contextmanager
def private_subdirectory(parent, name):
    fd = open_saved_dir(name, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


@contextmanager
def private_directory(path):
    # _open_stage walks every component with O_NOFOLLOW. Use the gateway's
    # exact mode/owner check for the final directory, without reopening it.
    checked = _open_stage(checked_dir(path))
    try:
        with private_subdirectory(checked, ".") as fd:
            yield fd
    finally:
        os.close(checked)


def identity(fd):
    info = os.fstat(fd)
    return (info.st_dev, info.st_ino)


def lock(directory):
    try:
        # Same inode-lock protocol as each gateway write/read operation.
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError("Kayıt dizini kullanımda. İşlem tamamlanınca tekrar dene.") from None


def entries(fd, limit):
    names = []
    with os.scandir(fd) as listing:
        for entry in listing:
            if len(names) >= limit:
                raise ValueError("Kayıt envanteri boyut sınırını aştı.")
            names.append(entry.name)
    return sorted(names)


def collect(open_groups):
    accounts, total = 0, 0
    snapshot = {}
    for group, fd in sorted(open_groups.items()):
        records = snapshot[group] = {}
        for name in entries(fd, MAX_FILES - accounts):
            if not GROUPS[group].fullmatch(name):
                raise ValueError("Kayıt dizininde beklenmeyen dosya var.")
            raw = saved_raw(fd, name, tasks=(group == "tasks"))
            accounts += 1
            total += len(raw)
            if total > MAX_BYTES:
                raise ValueError("Kayıtlar toplam 32 MiB sınırını aştı.")
            rows = saved_decode(raw, tasks=(group == "tasks"))
            texts = (row["title"] for row in rows) if group == "tasks" else (
                row[field] for row in rows for field in ("message", "answer")
            )
            if any(DEVICE_KEY.search(text) or _SERVICE_KEY.search(text) for text in texts):
                raise ValueError("Kayıtlarda sohbet veya cihaz anahtarı bulundu; yedek oluşturulmadı.")
            records[name] = raw
    return snapshot


def fingerprint(snapshot):
    digest = sha256(DOMAIN)
    for group, records in sorted(snapshot.items()):
        digest.update(group.encode("ascii") + b"\0")
        digest.update(len(records).to_bytes(4, "big"))
        for name, raw in sorted(records.items()):
            digest.update(name.encode("ascii") + b"\0")
            digest.update(sha256(raw).digest())
    return "sha256:" + digest.hexdigest()


def publish(staged, output_name, parent_fd):
    # Linux RENAME_NOREPLACE makes the directory visible atomically without
    # allowing a race to replace an empty target created by someone else.
    try:
        rename = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError as exc:
        raise ValueError("Bu Linux ortamı, üzerine yazmayan atomik dizin taşımayı desteklemiyor.") from exc
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(parent_fd, os.fsencode(staged), parent_fd, os.fsencode(output_name), 1) != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))


def write(target, snapshot):
    target = target.absolute()
    parent = checked_dir(target.parent)
    if not target.name or target.is_symlink() or target.exists():
        raise ValueError("Hedef henüz var olmayan bir dizin olmalı.")
    with private_directory(parent) as parent_fd:
        with tempfile.TemporaryDirectory(prefix=".aura-device-state-", dir=parent) as area:
            staged = Path(area)
            for group, records in snapshot.items():
                folder = staged / group
                folder.mkdir(mode=0o700)
                with private_directory(folder) as directory:
                    for name, raw in records.items():
                        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=directory)
                        with os.fdopen(fd, "wb") as file:
                            os.fchmod(file.fileno(), 0o600)
                            file.write(raw)
                            file.flush()
                            os.fsync(file.fileno())
                    os.fsync(directory)
            with private_directory(staged) as fd:
                os.fsync(fd)
            publish(staged.name, target.name, parent_fd)
            os.fsync(parent_fd)


def backup(sources, target):
    if not sources:
        raise ValueError("En az bir bağımsız görev veya sohbet kayıt dizini belirt.")
    paths = {group: checked_dir(path) for group, path in sources.items()}
    if any(target.absolute().is_relative_to(path) for path in paths.values()):
        raise ValueError("Yedek hedefi kaynak dizinlerin dışında olmalı.")
    with ExitStack() as stack:
        directories = {group: stack.enter_context(private_directory(path)) for group, path in paths.items()}
        ids = {identity(fd) for fd in directories.values()}
        if len(ids) != len(directories):
            raise ValueError("Görev ve sohbet kaynak dizinleri ayrı olmalı.")
        for fd in sorted(directories.values(), key=identity):
            lock(fd)
        snapshot = collect(directories)
    write(target, snapshot)
    return snapshot


def restore(source, target, expected):
    source = checked_dir(source)
    if not DIGEST.fullmatch(expected) or target.absolute().is_relative_to(source):
        raise ValueError("Özel ve bağımsız yedek özeti ile yedek dışında yeni hedef gerekli.")
    with ExitStack() as stack:
        source_fd = stack.enter_context(private_directory(source))
        lock(source_fd)
        groups = entries(source_fd, len(GROUPS))
        if not groups or set(groups) - set(GROUPS):
            raise ValueError("Yedek envanteri geçersiz.")
        directories = {group: stack.enter_context(private_subdirectory(source_fd, group)) for group in groups}
        for fd in sorted(directories.values(), key=identity):
            lock(fd)
        snapshot = collect(directories)
    if not hmac.compare_digest(fingerprint(snapshot), expected):
        raise ValueError("Yedek güvenilen özetle eşleşmiyor.")
    write(target, snapshot)
    return snapshot


def main():
    parser = argparse.ArgumentParser(description="Cihaz görevlerini ve sohbet kayıtlarını çevrimdışı yedekle.")
    commands = parser.add_subparsers(dest="action", required=True)
    save = commands.add_parser("backup")
    save.add_argument("--tasks-dir", type=Path)
    save.add_argument("--saved-chat-dir", type=Path)
    save.add_argument("--target", type=Path, required=True)
    load = commands.add_parser("restore")
    load.add_argument("--source", type=Path, required=True)
    load.add_argument("--target", type=Path, required=True)
    load.add_argument("--expected-fingerprint", required=True)
    args = parser.parse_args()
    try:
        if args.action == "backup":
            sources = {name: path for name, path in (
                ("tasks", args.tasks_dir), ("saved-chat", args.saved_chat_dir),
            ) if path is not None}
            snapshot = backup(sources, args.target)
        else:
            snapshot = restore(args.source, args.target, args.expected_fingerprint)
    except (OSError, ValueError, RecursionError):
        parser.exit(2, "Cihaz kayıtları taşınamadı. Özel 0700 dizinleri, hedefin yeni olduğunu, yedek özeti ve kilidi kontrol et.\n")
    print(json.dumps({"status": "backed_up" if args.action == "backup" else "restored",
                      "scope": "local_device_records_only", "groups": sorted(snapshot),
                      "files": sum(len(records) for records in snapshot.values()),
                      "fingerprint": fingerprint(snapshot)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
