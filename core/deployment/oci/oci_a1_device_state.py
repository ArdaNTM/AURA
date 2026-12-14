"""Offline byte-preserving backup and restore for AURA device task/chat stores."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import ExitStack, contextmanager
import ctypes
from datetime import datetime, timedelta, timezone
import fcntl
import hmac
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from oci_a1_verify_stage import _open_stage

# Use the exact same schema and no-follow file reading as the HTTPS application.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "https_chat"))
from gateway import (
    DEVICE_KEY, SAVED_BYTES, SAVED_LIMIT, SESSION_ID, SNIPPET_ID, TASK_LIMIT, PostgresClips, PostgresTasks,
    _SERVICE_KEY, _unique_pairs, open_saved_dir, saved_decode, saved_raw, task_title, valid_pg_clip,
)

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


PG_SCHEMA = "aura.device-task-postgres-snapshot.v1"
PG_DOMAIN = b"aura-postgres-device-tasks-v1\0"
PG_LIMIT = 96 * 1024
PG_FIELDS = {"id", "title", "completed", "created_at"}


PG_SEALED_MAGIC = b"AURA-PG-TASKS-AES256GCM-V1\0"
PG_SEALED_DOMAIN = b"aura-postgres-device-tasks-aes-gcm-v1\0"
PG_NONCE_BYTES = 12
PG_TAG_BYTES = 16
PG_SEALED_LIMIT = PG_LIMIT + len(PG_SEALED_MAGIC) + PG_NONCE_BYTES + PG_TAG_BYTES
PG_SEALED_SUFFIX = ".auraenc"

PG_CLIP_SCHEMA = "aura.device-clip-postgres-snapshot.v1"
PG_CLIP_MAGIC = b"AURA-PG-CLIPS-AES256GCM-V1\0"
PG_CLIP_SEALED_DOMAIN = b"aura-postgres-device-clips-aes-gcm-v1\0"
PG_CLIP_KEY_DOMAIN = b"aura-postgres-device-clips-aes-256-gcm-key-v1"
PG_CLIP_LIMIT = SAVED_BYTES + 4096
PG_CLIP_FIELDS = {"id", "message", "answer", "created_at"}
PG_DEVICE_SCHEMA = "aura.device-postgres-snapshot.v1"
PG_DEVICE_MAGIC = b"AURA-PG-DEVICE-AES256GCM-V1\0"
PG_DEVICE_SEALED_DOMAIN = b"aura-postgres-device-paired-aes-gcm-v1\0"
PG_DEVICE_KEY_DOMAIN = b"aura-postgres-device-paired-aes-256-gcm-key-v1"
PG_DEVICE_LIMIT = PG_LIMIT + PG_CLIP_LIMIT + 4096
FILE_MIGRATION = "export-file-device-for-postgres"
PG_ACTIONS = ("backup-postgres", "restore-postgres", "backup-postgres-clips", "restore-postgres-clips",
              "backup-postgres-device", "restore-postgres-device", "verify-postgres-device",
              "check-postgres-device")
PG_TARGET_CHECK = "check-postgres-device"
PG_ROTATE_KEY = "rotate-postgres-device-key"


class PostgresTargetMismatch(ValueError):
    """The selected account does not match the authenticated recovery snapshot."""



def pg_sealed_limit(clips, combined=False):
    if combined:
        return PG_DEVICE_LIMIT + len(PG_DEVICE_MAGIC) + PG_NONCE_BYTES + PG_TAG_BYTES
    if not clips:
        return PG_SEALED_LIMIT
    return PG_CLIP_LIMIT + len(PG_CLIP_MAGIC) + PG_NONCE_BYTES + PG_TAG_BYTES


def pg_instant(value):
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def pg_fingerprint(raw, *, sealed=False, clips=False, combined=False):
    domain = (PG_DEVICE_SEALED_DOMAIN if combined else PG_CLIP_SEALED_DOMAIN if clips
              else PG_SEALED_DOMAIN if sealed else PG_DOMAIN)
    return "sha256:" + sha256(domain + raw).hexdigest()


def pg_separate_key_directory(path, backup_parent):
    parent = checked_dir(path.parent)
    if parent.is_relative_to(backup_parent) or backup_parent.is_relative_to(parent):
        raise ValueError("Yedek ve şifreleme anahtarı ayrı özel dizinlerde olmalı.")
    return parent


def pg_encryption_key(path, backup_parent):
    path = path.absolute()
    parent = pg_separate_key_directory(path, backup_parent)
    with private_directory(parent) as directory:
        flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
        with os.fdopen(os.open(path.name, flags, dir_fd=directory), "rb") as file:
            info = os.fstat(file.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size != 32):
                raise ValueError("Anahtar kullanıcıya ait, bağlantısız 0600 kipli 32 bayt dosya olmalı.")
            key = file.read(33)
    if len(key) != 32:
        raise ValueError("256 bit ham yedekleme anahtarı gerekli.")
    return key


def pg_data_key(key, clips, combined=False):
    if not clips and not combined:
        return key  # Keep the existing task-envelope key and bytes compatible.
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    domain = PG_DEVICE_KEY_DOMAIN if combined else PG_CLIP_KEY_DOMAIN
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=domain).derive(key)


def pg_seal(payload, key, *, clips=False, combined=False):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    # Version marker is authenticated, while account and records are encrypted.
    magic = PG_DEVICE_MAGIC if combined else PG_CLIP_MAGIC if clips else PG_SEALED_MAGIC
    nonce = os.urandom(PG_NONCE_BYTES)
    return magic + nonce + AESGCM(pg_data_key(key, clips, combined)).encrypt(nonce, payload, magic)


def pg_unseal(envelope, key, *, clips=False, combined=False):
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    magic = PG_DEVICE_MAGIC if combined else PG_CLIP_MAGIC if clips else PG_SEALED_MAGIC
    offset = len(magic)
    end_nonce = offset + PG_NONCE_BYTES
    if not envelope.startswith(magic) or not end_nonce + PG_TAG_BYTES < len(envelope) <= pg_sealed_limit(clips, combined):
        raise ValueError("Şifreli PostgreSQL yedeği zarfı geçersiz.")
    try:
        return AESGCM(pg_data_key(key, clips, combined)).decrypt(envelope[offset:end_nonce], envelope[end_nonce:], magic)
    except InvalidTag:
        raise ValueError("Yedek anahtarı veya şifreli içerik doğrulanamadı.") from None


def pg_document(raw, account):
    if not 1 <= len(raw) <= PG_LIMIT or not SESSION_ID.fullmatch(account):
        raise ValueError("Görev yedeği boyutu veya hesap kimliği geçersiz.")
    document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    if (not isinstance(document, dict) or set(document) != {"schema", "account", "tasks"}
            or document["schema"] != PG_SCHEMA or document["account"] != account
            or not isinstance(document["tasks"], list) or len(document["tasks"]) > TASK_LIMIT):
        raise ValueError("Yedek sürümü, kayıt sınırı veya açıkça seçilen hesap eşleşmiyor.")
    seen = set()
    rows = []
    for row in document["tasks"]:
        if (not isinstance(row, dict) or set(row) != PG_FIELDS or not isinstance(row["id"], str)
                or not SNIPPET_ID.fullmatch(row["id"]) or row["id"] in seen or not task_title(row["title"])
                or DEVICE_KEY.search(row["title"]) or _SERVICE_KEY.search(row["title"])
                or type(row["completed"]) is not bool or not isinstance(row["created_at"], str)):
            raise ValueError("Yedekte geçersiz görev veya anahtar bulunuyor.")
        created = datetime.fromisoformat(row["created_at"])
        if created.utcoffset() is None or pg_instant(created) != row["created_at"]:
            raise ValueError("Yedek zamanı kanonik UTC biçiminde olmalı.")
        seen.add(row["id"])
        rows.append((account, row["id"], row["title"], row["completed"], created))
    return rows


def pg_clip_document(raw, account):
    if not 1 <= len(raw) <= PG_CLIP_LIMIT or not SESSION_ID.fullmatch(account):
        raise ValueError("Sohbet yedeği boyutu veya hesap kimliği geçersiz.")
    document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    if (not isinstance(document, dict) or set(document) != {"schema", "account", "clips"}
            or document["schema"] != PG_CLIP_SCHEMA or document["account"] != account
            or not isinstance(document["clips"], list) or len(document["clips"]) > SAVED_LIMIT):
        raise ValueError("Sohbet yedek sürümü, kayıt sınırı veya açıkça seçilen hesap eşleşmiyor.")
    seen, rows, clips = set(), [], []
    for row in document["clips"]:
        if (not isinstance(row, dict) or set(row) != PG_CLIP_FIELDS or not valid_pg_clip(row)
                or row["id"] in seen or not isinstance(row["created_at"], str)
                or any("\x00" in row[field] for field in ("message", "answer"))):
            raise ValueError("Yedekte geçersiz sohbet kaydı veya anahtar bulunuyor.")
        created = datetime.fromisoformat(row["created_at"])
        if created.utcoffset() is None or pg_instant(created) != row["created_at"]:
            raise ValueError("Yedek zamanı kanonik UTC biçiminde olmalı.")
        seen.add(row["id"])
        rows.append((account, row["id"], row["message"], row["answer"], created))
        clips.append({key: row[key] for key in ("id", "message", "answer")})
    if len(json.dumps(clips, ensure_ascii=False, separators=(",", ":")).encode()) > SAVED_BYTES:
        raise ValueError("Sohbet kayıtları toplam boyut sınırını aştı.")
    return rows


def pg_file(path, *, sealed=False):
    path = path.absolute()
    parent = checked_dir(path.parent)
    if path.suffix != (PG_SEALED_SUFFIX if sealed else ".json"):
        raise ValueError("Dosya uzantısı seçilen yedek biçimine uymuyor.")
    return path, parent


def pg_read(source, *, sealed=False, clips=False, combined=False):
    source, parent = pg_file(source, sealed=sealed)
    limit = pg_sealed_limit(clips, combined) if sealed else PG_LIMIT
    with private_directory(parent) as directory:
        flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
        with os.fdopen(os.open(source.name, flags, dir_fd=directory), "rb") as file:
            info = os.fstat(file.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                    or stat.S_IMODE(info.st_mode) != 0o600):
                raise ValueError("Yedek kullanıcıya ait, bağlantısız 0600 kipli normal dosya olmalı.")
            raw = file.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("PostgreSQL yedeği çok büyük.")
    return raw


def pg_write(target, raw, *, sealed=False):
    target, parent = pg_file(target, sealed=sealed)
    if target.exists() or target.is_symlink():
        raise ValueError("Var olan yedek dosyasının üzerine yazılmaz.")
    with private_directory(parent) as directory:
        handle, temporary = tempfile.mkstemp(prefix=".aura-pg-tasks-", dir=parent)
        name = Path(temporary).name
        try:
            with os.fdopen(handle, "wb") as file:
                os.fchmod(file.fileno(), 0o600)
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
            publish(name, target.name, directory)
            os.fsync(directory)
        finally:
            try:
                os.unlink(name, dir_fd=directory)
            except FileNotFoundError:
                pass


async def pg_capture_rows(connection, account, *, clips):
    statement = (
        "SELECT id, message, answer, created_at FROM aura_device.saved_clips_v1 "
        "WHERE account = $1 ORDER BY created_at, id LIMIT 25"
        if clips else
        "SELECT id, title, completed, created_at FROM aura_device.tasks_v1 "
        "WHERE account = $1 ORDER BY created_at, id LIMIT 65"
    )
    result = await connection.fetch(statement, account)
    return [{**dict(row), "created_at": pg_instant(row["created_at"])} for row in result]


async def pg_capture(store, account, *, clips=False, combined=False):
    connection = await store.connect()
    try:
        # Both datasets use exactly the same database snapshot in combined mode.
        async with connection.transaction(isolation="repeatable_read", readonly=True):
            if combined:
                return {name: await pg_capture_rows(connection, account, clips=use_clips)
                        for name, use_clips in (("tasks", False), ("clips", True))}
            return await pg_capture_rows(connection, account, clips=clips)
    finally:
        await connection.close(timeout=2)


async def pg_insert_rows(connection, rows, *, clips):
    insert = (
        "INSERT INTO aura_device.saved_clips_v1 (account, id, message, answer, created_at) "
        "VALUES ($1, $2, $3, $4, $5)"
        if clips else
        "INSERT INTO aura_device.tasks_v1 (account, id, title, completed, created_at) "
        "VALUES ($1, $2, $3, $4, $5)"
    )
    if rows:
        await connection.executemany(insert, rows)


async def pg_insert(store, account, rows, *, clips=False, combined=False):
    groups = ((False, rows["tasks"]), (True, rows["clips"])) if combined else ((clips, rows),)
    connection = await store.connect()
    try:
        async with connection.transaction():
            # Same writer locks as HTTPS. Combined operations always lock tasks first.
            for use_clips, _ in groups:
                await (PostgresClips if use_clips else PostgresTasks).lock_account(connection, account)
            for use_clips, _ in groups:
                occupied = (
                    "SELECT EXISTS(SELECT 1 FROM aura_device.saved_clips_v1 WHERE account = $1)"
                    if use_clips else "SELECT EXISTS(SELECT 1 FROM aura_device.tasks_v1 WHERE account = $1)"
                )
                if await connection.fetchval(occupied, account):
                    raise ValueError("Hedef hesabın mevcut kayıtları var; geri yükleme yapılmadı.")
            for use_clips, items in groups:
                await pg_insert_rows(connection, items, clips=use_clips)
    finally:
        await connection.close(timeout=2)


def pg_encode(document):
    return (json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def pg_device_document(raw, account):
    if not 1 <= len(raw) <= PG_DEVICE_LIMIT:
        raise ValueError("Birleşik cihaz yedeği boyutu geçersiz.")
    document = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    if (not isinstance(document, dict) or set(document) != {"schema", "account", "tasks", "clips"}
            or document["schema"] != PG_DEVICE_SCHEMA or document["account"] != account):
        raise ValueError("Birleşik yedek sürümü veya açıkça seçilen hesap eşleşmiyor.")
    return {
        "tasks": pg_document(pg_encode({"schema": PG_SCHEMA, "account": account, "tasks": document["tasks"]}), account),
        "clips": pg_clip_document(pg_encode({"schema": PG_CLIP_SCHEMA, "account": account, "clips": document["clips"]}), account),
    }


def pg_authenticated_payload(args, artifact, encryption_key, *, sealed, clips, combined):
    """Authenticate a private artifact before attempting any DB connection."""
    raw = pg_read(artifact, sealed=sealed, clips=clips, combined=combined)
    actual = pg_fingerprint(raw, sealed=sealed, clips=clips, combined=combined)
    if not DIGEST.fullmatch(args.expected_fingerprint) or not hmac.compare_digest(
        actual, args.expected_fingerprint,
    ):
        raise ValueError("PostgreSQL yedeği güvenilen özetle eşleşmiyor.")
    plaintext = pg_unseal(raw, encryption_key, clips=clips, combined=combined) if sealed else raw
    return raw, plaintext


def pg_open_backup(args, artifact, encryption_key, *, sealed, clips, combined, document):
    raw, plaintext = pg_authenticated_payload(args, artifact, encryption_key, sealed=sealed,
                                              clips=clips, combined=combined)
    return raw, document(plaintext, args.account)


def rotate_postgres_device_key(args):
    """Re-seal one existing combined backup, without touching its database or original."""
    if not SESSION_ID.fullmatch(args.account):
        raise ValueError("Açık ve geçerli v1 sunucu hesap kimliği gerekli.")
    source, source_parent = pg_file(args.source, sealed=True)
    target, target_parent = pg_file(args.target, sealed=True)
    if target.exists() or target.is_symlink():
        raise ValueError("Var olan yedek dosyasının üzerine yazılmaz.")
    # Neither key may be stored alongside either archive, even during rotation.
    old_key = pg_encryption_key(args.encryption_key_file, source_parent)
    new_key = pg_encryption_key(args.new_encryption_key_file, target_parent)
    pg_separate_key_directory(args.encryption_key_file, target_parent)
    pg_separate_key_directory(args.new_encryption_key_file, source_parent)
    if hmac.compare_digest(old_key, new_key):
        raise ValueError("Yeni yedek anahtarı eskisinden farklı olmalı.")
    _, plaintext = pg_authenticated_payload(args, source, old_key, sealed=True,
                                            clips=False, combined=True)
    rows = pg_device_document(plaintext, args.account)
    rotated = pg_seal(plaintext, new_key, combined=True)
    pg_write(target, rotated, sealed=True)
    return {"status": "backup_key_rotated_offline", "scope": "one_postgres_device_task_and_clip_account",
            "records": sum(map(len, rows.values())), "groups": {name: len(group) for name, group in rows.items()},
            "fingerprint": pg_fingerprint(rotated, sealed=True, combined=True), "cipher": "AES-256-GCM"}


def pg_check_target(store, account, expected):
    """Read both declared tables atomically, without locking or changing account state."""
    items = asyncio.run(pg_capture(store, account, combined=True))
    actual = pg_device_document(pg_encode({"schema": PG_DEVICE_SCHEMA, "account": account, **items}), account)
    # DB output is canonical by created_at/id. A backup may have been produced
    # by legacy migration; compare rows (including timestamps), not JSON order.
    def ordered(group):
        return sorted(group, key=lambda row: (row[-1], row[1]))

    if any(ordered(actual[name]) != ordered(expected[name]) for name in ("tasks", "clips")):
        raise PostgresTargetMismatch("Hedef cihaz kayıtları doğrulanmış yedekle eşleşmiyor.")



def pg_command(args):
    if not SESSION_ID.fullmatch(args.account):
        raise ValueError("Açık ve geçerli v1 sunucu hesap kimliği gerekli.")
    exporting = args.action.startswith("backup-postgres")
    clips = args.action in {"backup-postgres-clips", "restore-postgres-clips"}
    combined = args.action.endswith("-device")
    sealed = args.encryption_key_file is not None
    if (clips or combined) and not sealed:
        raise ValueError("Sohbet veya birleşik cihaz yedeği yalnız şifreli biçimde desteklenir.")
    document = pg_device_document if combined else pg_clip_document if clips else pg_document
    schema, contents = (PG_CLIP_SCHEMA, "clips") if clips else (PG_SCHEMA, "tasks")
    artifact, parent = pg_file(args.target if exporting else args.source, sealed=sealed)
    encryption_key = pg_encryption_key(args.encryption_key_file, parent) if sealed else None
    if exporting:
        target = artifact
        if target.exists() or target.is_symlink():
            raise ValueError("Var olan yedek dosyasının üzerine yazılmaz.")
        with private_directory(parent):
            pass
    else:
        raw, rows = pg_open_backup(args, artifact, encryption_key, sealed=sealed,
                                   clips=clips, combined=combined, document=document)
        if args.action == "verify-postgres-device":
            return {"status": "backup_verified_offline",
                    "scope": "one_postgres_device_task_and_clip_account",
                    "records": sum(map(len, rows.values())),
                    "groups": {name: len(group) for name, group in rows.items()},
                    "fingerprint": args.expected_fingerprint, "cipher": "AES-256-GCM"}
    # This operator tool may use a narrowly scoped read-only export role.
    # PostgreSQL itself checks required table grants during the fixed SQL.
    store = (PostgresClips if clips else PostgresTasks)(args.config, check_ready=False)
    try:
        if exporting:
            items = asyncio.run(pg_capture(store, args.account, clips=clips, combined=combined))
            plaintext = pg_encode(
                {"schema": PG_DEVICE_SCHEMA, "account": args.account, **items} if combined
                else {"schema": schema, "account": args.account, contents: items}
            )
            rows = document(plaintext, args.account)
            raw = pg_seal(plaintext, encryption_key, clips=clips, combined=combined) if sealed else plaintext
            pg_write(target, raw, sealed=sealed)
        elif args.action == PG_TARGET_CHECK:
            pg_check_target(store, args.account, rows)
        else:
            asyncio.run(pg_insert(store, args.account, rows, clips=clips, combined=combined))
    except (store.driver.PostgresError, store.driver.InterfaceError, TimeoutError):
        raise ValueError("Yerel PostgreSQL isteği tamamlanamadı.") from None
    status = ("backed_up" if exporting else "target_matches_backup" if args.action == PG_TARGET_CHECK
              else "restored")
    return {"status": status, "scope": ("one_postgres_device_task_and_clip_account" if combined
                      else "one_postgres_device_clip_account" if clips else "one_postgres_device_task_account"),
            "records": sum(map(len, rows.values())) if combined else len(rows),
            **({"groups": {name: len(group) for name, group in rows.items()}} if combined else {}),
            "fingerprint": pg_fingerprint(raw, sealed=sealed, clips=clips, combined=combined),
            **({"cipher": "AES-256-GCM"} if sealed else {})}


def export_file_device(args):
    """Seal one legacy v1 account for the existing atomic PostgreSQL restore."""
    if not SESSION_ID.fullmatch(args.account):
        raise ValueError("Açık ve geçerli v1 sunucu hesap kimliği gerekli.")
    locations = {"tasks": checked_dir(args.tasks_dir), "clips": checked_dir(args.saved_chat_dir)}
    target, target_parent = pg_file(args.target, sealed=True)
    key_parent = checked_dir(args.encryption_key_file.parent)
    for location in locations.values():
        if target.is_relative_to(location) or key_parent.is_relative_to(location):
            raise ValueError("Yedek ve anahtar kaynak kayıt dizinlerinin dışında olmalı.")
    key = pg_encryption_key(args.encryption_key_file, target_parent)
    digest = sha256(args.account.encode("ascii")).hexdigest()
    items = {}
    with ExitStack() as stack:
        directories = {name: stack.enter_context(private_directory(path)) for name, path in locations.items()}
        if len(set(map(identity, directories.values()))) != len(directories):
            raise ValueError("Görev ve sohbet kaynak dizinleri ayrı olmalı.")
        for directory in sorted(directories.values(), key=identity):
            lock(directory)
        # Legacy file rows have no timestamps. The migration time plus row
        # offsets preserves each original list order even for unordered IDs.
        captured = datetime.now(timezone.utc)
        for group, directory in directories.items():
            tasks = group == "tasks"
            filename = ("tasks-" if tasks else "") + digest + ".json"
            try:
                raw = saved_raw(directory, filename, tasks=tasks)
            except FileNotFoundError:
                rows = []
            else:
                rows = saved_decode(raw, tasks=tasks)
            items[group] = [{**row, "created_at": pg_instant(captured + timedelta(microseconds=index))}
                            for index, row in enumerate(rows)]
    if not any(items.values()):
        raise ValueError("Seçilen hesapta taşınabilir cihaz kaydı bulunmadı.")
    plaintext = pg_encode({"schema": PG_DEVICE_SCHEMA, "account": args.account, **items})
    rows = pg_device_document(plaintext, args.account)
    envelope = pg_seal(plaintext, key, combined=True)
    pg_write(target, envelope, sealed=True)
    return {"status": "file_device_exported_offline", "scope": "one_postgres_device_task_and_clip_account",
            "records": sum(map(len, rows.values())), "groups": {name: len(group) for name, group in rows.items()},
            "fingerprint": pg_fingerprint(envelope, sealed=True, combined=True), "cipher": "AES-256-GCM"}


def main():
    parser = argparse.ArgumentParser(description="Cihaz görevlerini ve kayıtlı sohbetleri yedekle, geri yükle veya doğrula.")
    commands = parser.add_subparsers(dest="action", required=True)
    save = commands.add_parser("backup")
    save.add_argument("--tasks-dir", type=Path)
    save.add_argument("--saved-chat-dir", type=Path)
    save.add_argument("--target", type=Path, required=True)
    load = commands.add_parser("restore")
    load.add_argument("--source", type=Path, required=True)
    load.add_argument("--target", type=Path, required=True)
    load.add_argument("--expected-fingerprint", required=True)
    migrate = commands.add_parser(FILE_MIGRATION)
    for name in ("tasks-dir", "saved-chat-dir", "target", "encryption-key-file"):
        migrate.add_argument("--" + name, type=Path, required=True)
    migrate.add_argument("--account", required=True)
    rotate = commands.add_parser(PG_ROTATE_KEY, help="Birleşik cihaz yedeğini çevrimdışı yeni anahtarla şifrele.")
    for name in ("source", "target", "encryption-key-file", "new-encryption-key-file"):
        rotate.add_argument("--" + name, type=Path, required=True)
    rotate.add_argument("--account", required=True)
    rotate.add_argument("--expected-fingerprint", required=True)
    for name in PG_ACTIONS:
        command = commands.add_parser(name)
        if name != "verify-postgres-device":
            command.add_argument("--config", type=Path, required=True)
        command.add_argument("--account", required=True)
        command.add_argument("--encryption-key-file", type=Path, required=name.endswith(("-clips", "-device")))
        if name.startswith("backup-postgres"):
            command.add_argument("--target", type=Path, required=True)
        else:
            command.add_argument("--source", type=Path, required=True)
            command.add_argument("--expected-fingerprint", required=True)
    args = parser.parse_args()
    try:
        if args.action == PG_ROTATE_KEY:
            print(json.dumps(rotate_postgres_device_key(args), sort_keys=True))
            return 0
        if args.action == FILE_MIGRATION:
            print(json.dumps(export_file_device(args), sort_keys=True))
            return 0
        if args.action in PG_ACTIONS:
            print(json.dumps(pg_command(args), sort_keys=True))
            return 0
        if args.action == "backup":
            sources = {name: path for name, path in (
                ("tasks", args.tasks_dir), ("saved-chat", args.saved_chat_dir),
            ) if path is not None}
            snapshot = backup(sources, args.target)
        else:
            snapshot = restore(args.source, args.target, args.expected_fingerprint)
    except (ImportError, OSError, ValueError, OverflowError, RecursionError) as exc:
        if args.action == PG_ROTATE_KEY:
            parser.exit(2, "Yedek anahtarı yenilenemedi; hesabı, güvenilen özeti, farklı özel anahtarları ve yeni .auraenc hedefini kontrol et.\n")
        if args.action == FILE_MIGRATION:
            parser.exit(2, "Cihaz kayıtları dışa aktarılamadı. Hesabı, özel kaynak dizinlerini, ayrı anahtarı ve yeni .auraenc hedefini kontrol et.\n")
        if args.action == PG_TARGET_CHECK:
            if isinstance(exc, PostgresTargetMismatch):
                parser.exit(3, "Hedef cihaz kayıtları doğrulanmış yedekle eşleşmiyor; cihazları henüz bağlama.\n")
            parser.exit(2, "Hedef cihaz kayıtları sınanamadı; hesabı, özel yedeği, güvenilen özeti, anahtarı ve PostgreSQL okuma izinlerini kontrol et.\n")
        if args.action == "verify-postgres-device":
            parser.exit(2, "Cihaz yedeği doğrulanamadı; özel dosyaları, hesabı, anahtarı ve güvenilen özeti kontrol et.\n")
        if args.action in PG_ACTIONS:
            parser.exit(2, "PostgreSQL yedeği işlemi yapılmadı; özel dosyaları, varsa şifreleme anahtarını, hesabı ve özeti, boş hedef hesabı veya PostgreSQL izinlerini kontrol et.\n")
        parser.exit(2, "Cihaz kayıtları taşınamadı. Özel 0700 dizinleri, hedefin yeni olduğunu, yedek özeti ve kilidi kontrol et.\n")
    print(json.dumps({"status": "backed_up" if args.action == "backup" else "restored",
                      "scope": "local_device_records_only", "groups": sorted(snapshot),
                      "files": sum(len(records) for records in snapshot.values()),
                      "fingerprint": fingerprint(snapshot)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
