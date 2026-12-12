"""Portable SQLite backup/restore for the default AURA Ampere A1 profile."""

from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import tempfile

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


def copy_database(source: Path, target: Path) -> None:
    # URI read-only mode prevents a misspelled source from creating a new DB.
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=1)) as original:
        original.execute("PRAGMA query_only=ON")
        with closing(sqlite3.connect(target)) as backup:
            original.backup(backup, pages=128)
            if backup.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("SQLite bütünlük kontrolü başarısız.")
    target.chmod(0o600)


def transfer(source: Path, target: Path, *, restoring: bool) -> int:
    if source.is_symlink() or not source.is_dir():
        raise ValueError("Kaynak mevcut ve gerçek bir dizin olmalı.")
    source = source.resolve(strict=True)
    target = target.absolute()
    parent = target.parent.resolve(strict=True)
    target = parent / target.name
    if target.exists() or target.is_symlink() or source in target.parents:
        raise ValueError("Hedef kaynak dışında ve henüz var olmayan bir dizin olmalı.")
    if restoring:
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
            copy_database(path, destination)
        staged.rename(target)
    except BaseException:
        target.rmdir()
        raise
    finally:
        if staged is not None and staged.exists():
            shutil.rmtree(staged)
    return len(entries)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup-sqlite", "restore-sqlite"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    try:
        count = transfer(args.source, args.target, restoring=args.action == "restore-sqlite")
    except (ValueError, sqlite3.Error, OSError) as exc:
        # Avoid echoing raw paths, credentials, or data rows from failures.
        message = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        parser.exit(1, f"İşlem tamamlanamadı: {message}\n")
    print(f"{count} SQLite veritabanı doğrulandı. Canlı durum dizini değiştirilmedi.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
