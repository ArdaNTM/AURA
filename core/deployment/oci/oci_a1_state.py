"""Portable SQLite backup/restore for the default AURA Ampere A1 profile."""

from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile
import time

# Match Linux defaults in main.py and the first-party episodic memory. Do not
# scan arbitrary files, upload them, or copy configuration/credentials.
DATABASES = tuple(
    Path(name)
    for name in (
        ".aura/episodic-memory.sqlite3",
        "AURA/approvals.sqlite3",
        "AURA/graph-memory.sqlite3",
        "AURA/tasks.sqlite3",
        "AURA/workflows.sqlite3",
        "data/hierarchical-memory.sqlite3",
    )
)


def checked_file(root: Path, relative: Path) -> Path | None:
    candidate = root
    for part in relative.parts:
        candidate /= part
        if candidate.is_symlink():
            raise ValueError(f"Sembolik bağlantı kabul edilmez: {relative}")
    if not candidate.exists():
        return None
    if not candidate.is_file():
        raise ValueError(f"Normal dosya değil: {relative}")
    for suffix in ("-wal", "-shm", "-journal"):
        sidecar = candidate.with_name(candidate.name + suffix)
        if sidecar.is_symlink() or (sidecar.exists() and not sidecar.is_file()):
            raise ValueError(f"Geçersiz SQLite yan dosyası: {relative}")
    return candidate


def restore_inventory(root: Path) -> None:
    permitted = set(DATABASES)
    folders = {item.parent for item in permitted}
    for path in root.rglob("*"):
        rel = path.relative_to(root)
        if path.is_symlink() or not (
            (path.is_dir() and rel in folders) or (path.is_file() and rel in permitted)
        ):
            raise ValueError("Yedek beklenmeyen dosya veya dizin içeriyor.")


def copy_database(source: Path, target: Path, *, closed_snapshot: bool = False) -> None:
    # URI read-only mode prevents a misspelled source from creating a new DB.
    # Closed, inventory-checked snapshots never have WAL sidecars. Immutable
    # access there prevents SQLite from attempting to create one; live backup
    # must keep normal read-only semantics to include committed WAL records.
    mode = "?mode=ro&immutable=1" if closed_snapshot else "?mode=ro"
    with closing(sqlite3.connect(source.as_uri() + mode, uri=True, timeout=1)) as original:
        original.execute("PRAGMA query_only=ON")
        with closing(sqlite3.connect(target)) as backup:
            original.backup(backup, pages=128)
            if backup.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite bütünlük kontrolü başarısız.")
    target.chmod(0o600)


def transfer(
    source: Path, target: Path, *, restoring: bool, expected_fingerprint: str | None = None,
) -> int:
    if source.is_symlink() or not source.is_dir():
        raise ValueError("Kaynak mevcut ve gerçek bir dizin olmalı.")
    source = source.resolve(strict=True)
    target = target.absolute()
    parent = target.parent.resolve(strict=True)
    target = parent / target.name
    if target.exists() or target.is_symlink() or source in target.parents:
        raise ValueError("Hedef kaynak dışında ve henüz var olmayan bir dizin olmalı.")
    pinned_bytes = None
    if expected_fingerprint is not None:
        if not restoring:
            raise ValueError("Yedek özeti yalnız geri yüklemede karşılaştırılabilir.")
        pinned_bytes = _snapshot_bytes(source)
        _check_fingerprint(pinned_bytes, expected_fingerprint)
    elif restoring:
        restore_inventory(source)
    entries = [
        (relative, path)
        for relative in DATABASES
        if (path := checked_file(source, relative)) is not None
    ]
    if not entries:
        raise ValueError("Varsayılan profil altında yedeklenecek SQLite dosyası yok.")
    # Reserve the exact output name before writing, without replacing an old
    # state directory. Partial records remain in a private sibling until staged.
    target.mkdir(mode=0o700, exist_ok=False)
    staged = None
    try:
        staged = Path(tempfile.mkdtemp(prefix=".aura-sqlite-", dir=parent))
        for relative, path in entries:
            destination = staged / relative
            destination.parent.mkdir(exist_ok=True, mode=0o700)
            copy_database(path, destination, closed_snapshot=restoring)
        if pinned_bytes is not None and _snapshot_bytes(source) != pinned_bytes:
            raise ValueError("Geri yükleme sırasında kaynak yedek değişti.")
        staged.rename(target)
    except BaseException:
        target.rmdir()
        raise
    finally:
        if staged is not None and staged.exists():
            shutil.rmtree(staged)
    return len(entries)


REHEARSAL_MAX_BYTES = 512 * 1024 * 1024
# SQLite backup updates these destination header bookkeeping fields. Preserve
# page size/count, encoding, user_version, application_id and every other byte.
# SQLite database header offsets: https://www.sqlite.org/fileformat.html#the_database_header
BACKUP_HEADER_BOOKKEEPING = ((24, 28), (40, 44), (92, 100))
SQLITE_MAGIC = b"SQLite format 3\0"
ORDINARY_TABLE = re.compile(r"^CREATE\s+TABLE\s", re.IGNORECASE)
MAX_SCHEMA_TABLES = 4096
FINGERPRINT = re.compile(r"sha256:[0-9a-f]{64}")
SNAPSHOT_FINGERPRINT_DOMAIN = b"aura-oci-a1-sqlite-snapshot-v1\0"


def _snapshot_entries(root: Path) -> list[tuple[Path, Path]]:
    restore_inventory(root)
    entries = []
    total = 0
    for relative in DATABASES:
        path = checked_file(root, relative)
        if path is not None:
            info = path.lstat()
            if info.st_nlink != 1 or info.st_size < 1:
                raise ValueError("Prova yalnız normal, tek bağlantılı kapalı yedek dosyalarını kabul eder.")
            total += info.st_size
            entries.append((relative, path))
    if not entries:
        raise ValueError("Varsayılan profil altında prova edilecek SQLite yedeği yok.")
    if total > REHEARSAL_MAX_BYTES:
        raise ValueError("Prova toplam 512 MiB'ı aşan SQLite yedekleri için desteklenmiyor.")
    return entries


def _file_digest(path: Path, *, normalize_header: bool = False) -> bytes:
    digest = hashlib.sha256()
    total = 0
    with path.open("rb") as stream:
        header = bytearray(stream.read(100))
        if normalize_header:
            if len(header) != 100 or not header.startswith(SQLITE_MAGIC):
                raise ValueError("Prova kopyasının SQLite dosya başlığı geçersiz.")
            for start, end in BACKUP_HEADER_BOOKKEEPING:
                header[start:end] = b"\0" * (end - start)
        digest.update(header)
        total += len(header)
        while chunk := stream.read(1024 * 1024):
            total += len(chunk)
            if total > REHEARSAL_MAX_BYTES:
                raise ValueError("Prova sırasında SQLite dosyası boyut sınırını aştı.")
            digest.update(chunk)
    return digest.digest()


def _integrity_check(path: Path) -> None:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=1)) as database:
        database.execute("PRAGMA query_only=ON")
        database.execute("PRAGMA trusted_schema=OFF")
        database.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16 * 1024 * 1024)
        deadline = time.monotonic() + 120
        database.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
        # Read only schema metadata, not domain rows or virtual-table content.
        # The default AURA profile has ordinary tables. Unsupported schemas
        # are blocked before diagnostics or transfer, not opened as tools.
        for index, (definition,) in enumerate(database.execute(
            "SELECT sql FROM sqlite_schema WHERE type = 'table'",
        )):
            if (index >= MAX_SCHEMA_TABLES or not isinstance(definition, str)
                    or not ORDINARY_TABLE.match(definition)):
                raise ValueError("Prova yalnız sıradan SQLite tablolarından oluşan yedekleri destekler.")
        # One fixed SQLite diagnostic; never replay or evaluate an SQL dump.
        if database.execute("PRAGMA integrity_check(1)").fetchall() != [("ok",)]:
            raise ValueError("SQLite bütünlük kontrolü başarısız.")


def _snapshot_bytes(root: Path) -> dict[Path, bytes]:
    return {relative: _file_digest(path) for relative, path in _snapshot_entries(root)}


def _fingerprint(snapshot: dict[Path, bytes]) -> str:
    digest = hashlib.sha256(SNAPSHOT_FINGERPRINT_DOMAIN)
    for relative, physical in sorted(snapshot.items(), key=lambda entry: entry[0].as_posix()):
        key = relative.as_posix().encode("ascii")
        digest.update(len(key).to_bytes(4, "big"))
        digest.update(key)
        digest.update(physical)
    return "sha256:" + digest.hexdigest()


def _check_fingerprint(snapshot: dict[Path, bytes], expected: str) -> None:
    if not FINGERPRINT.fullmatch(expected):
        raise ValueError("Güvenilen yedek özeti sha256: ve 64 küçük onaltılık basamak içermeli.")
    if not hmac.compare_digest(_fingerprint(snapshot), expected):
        raise ValueError("Kapalı yedek güvenilen özetle eşleşmiyor.")


def fingerprint(source: Path) -> dict[str, object]:
    if source.is_symlink() or not source.is_dir():
        raise ValueError("Kaynak mevcut ve gerçek bir kapalı yedek dizini olmalı.")
    source = source.resolve(strict=True)
    entries = _snapshot_entries(source)
    before = {relative: _file_digest(path) for relative, path in entries}
    for _, original in entries:
        _integrity_check(original)
    if _snapshot_bytes(source) != before:
        raise ValueError("Özet alınırken kaynak yedek değişti.")
    return {
        "status": "sqlite_backup_fingerprinted",
        "scope": "closed_backup_byte_identity_not_signature_or_live_restore",
        "databases_checked": len(before),
        "snapshot_fingerprint": _fingerprint(before),
    }


def rehearse(source: Path, scratch: Path, *, expected_fingerprint: str | None = None) -> dict[str, object]:
    if os.name != "posix" or not hasattr(os, "geteuid"):
        raise ValueError("Salt okunur geri yükleme provası bir POSIX sistemde çalıştırılmalı.")
    if source.is_symlink() or not source.is_dir() or scratch.is_symlink() or not scratch.is_dir():
        raise ValueError("Kaynak ve prova üst dizini mevcut ve gerçek dizinler olmalı.")
    source = source.resolve(strict=True)
    scratch = scratch.resolve(strict=True)
    info = scratch.stat()
    if (scratch == source or source in scratch.parents
            or info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("Prova üst dizini kaynak dışında, kullanıcıya ait ve 0700 izinli olmalı.")

    entries = _snapshot_entries(source)
    before = {name: _file_digest(path) for name, path in entries}
    if expected_fingerprint is not None:
        _check_fingerprint(before, expected_fingerprint)
    for _, original in entries:
        _integrity_check(original)
    with tempfile.TemporaryDirectory(prefix=".aura-sqlite-rehearsal-", dir=scratch) as area:
        restored = Path(area) / "restored"
        count = transfer(source, restored, restoring=True)
        if count != len(entries):
            raise ValueError("Prova sırasında yedek envanteri değişti.")
        for relative, original in entries:
            clone = restored / relative
            _integrity_check(clone)
            if not hmac.compare_digest(_file_digest(original, normalize_header=True),
                                       _file_digest(clone, normalize_header=True)):
                raise ValueError("Prova kopyasının SQLite sayfaları yedekle eşleşmedi.")
        if _snapshot_bytes(source) != before:
            raise ValueError("Prova sırasında kaynak yedek değişti.")
    return {
        "status": "sqlite_restore_rehearsed",
        "scope": "closed_backup_disposable_roundtrip_not_live_restore",
        "databases_checked": count,
        "copied_pages_match": True,
        "backup_bytes_unchanged": True,
        "scratch_copy_removed": True,
        **({"expected_fingerprint_matches": True} if expected_fingerprint is not None else {}),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup-sqlite", "restore-sqlite", "rehearse-sqlite", "fingerprint-sqlite"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path, nargs="?", help="Yeni hedef veya prova için mevcut özel üst dizin")
    parser.add_argument("--expected-fingerprint", help="Özel, bağımsız kayıttaki tam sha256: yedek özeti")
    args = parser.parse_args()
    if args.action == "fingerprint-sqlite":
        if args.target is not None or args.expected_fingerprint is not None:
            parser.error("fingerprint-sqlite yalnız kaynak dizinini alır.")
    elif args.target is None:
        parser.error("Bu işlem bir hedef dizin gerektirir.")
    if args.action == "backup-sqlite" and args.expected_fingerprint is not None:
        parser.error("--expected-fingerprint yalnız geri yükleme ve prova için kullanılabilir.")
    try:
        if args.action == "fingerprint-sqlite":
            print(json.dumps(fingerprint(args.source), sort_keys=True))
            return 0
        if args.action == "rehearse-sqlite":
            print(json.dumps(rehearse(args.source, args.target, expected_fingerprint=args.expected_fingerprint),
                             sort_keys=True))
            return 0
        count = transfer(args.source, args.target, restoring=args.action == "restore-sqlite",
                         expected_fingerprint=args.expected_fingerprint)
    except (ValueError, sqlite3.Error, OSError) as exc:
        # Avoid echoing raw paths, credentials, or data rows from failures.
        message = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        parser.exit(1, f"İşlem tamamlanamadı: {message}\n")
    print(f"{count} SQLite veritabanı doğrulandı. Canlı durum dizini değiştirilmedi.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
