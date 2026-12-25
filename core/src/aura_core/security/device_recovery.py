"""Declared, offline recovery of selected device conversation history.

Only an owner's bounded text history is copied into a fresh private store.
Session rows, token digests and approval state are never read or imported.
"""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import tempfile

from aura_core.security.device_sessions import (
    DeviceSessionUnavailable, _OWNER, _device, _private_file,
    initialize_device_store, require_private_device_directory,
)

_MAX_CONVERSATIONS = 100
_MAX_MESSAGES = 80
_MAX_SNAPSHOT = 64 * 1024 * 1024


def restore_device_history(*, snapshot: Path, destination: Path, owner_id: str) -> int:
    if type(owner_id) is not str or not _OWNER.fullmatch(owner_id) or snapshot == destination:
        raise ValueError("A distinct owner-scoped destination is required")
    if snapshot.resolve(strict=True) != snapshot or destination.resolve() != destination:
        raise ValueError("Recovery requires canonical absolute paths")
    require_private_device_directory(destination.parent)
    _private_file(snapshot)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("Recovery destination already exists")
    if snapshot.stat().st_size > _MAX_SNAPSHOT or any(
        snapshot.with_name(snapshot.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")
    ):
        raise DeviceSessionUnavailable("A bounded closed SQLite snapshot is required")

    try:
        # Only a closed, immutable snapshot is accepted. never open it read/write.
        source = sqlite3.connect(snapshot.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=1)
        try:
            source.execute("PRAGMA trusted_schema = OFF")
            if source.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise DeviceSessionUnavailable("Conversation snapshot failed integrity validation")
            tables = set(source.execute(
                """SELECT name FROM sqlite_schema WHERE type='table'
                   AND name IN ('device_conversations','device_messages')"""
            ).fetchall())
            if tables != {("device_conversations",), ("device_messages",)}:
                raise DeviceSessionUnavailable("Backup does not contain trusted history structure")
            conversations = source.execute(
                """SELECT id, revision, updated_at FROM device_conversations
                   WHERE owner_id=? ORDER BY id LIMIT ?""", (owner_id, _MAX_CONVERSATIONS + 1),
            ).fetchall()
            if len(conversations) > _MAX_CONVERSATIONS:
                raise DeviceSessionUnavailable("Conversation snapshot exceeds limits")
            with tempfile.TemporaryDirectory(prefix=".history-recovery-", dir=destination.parent) as stage:
                staged = Path(stage) / "recovered.sqlite3"
                initialize_device_store(staged)
                target = sqlite3.connect(staged)
                try:
                    target.execute("PRAGMA foreign_keys=ON")
                    with target:
                        for conversation_id, revision, updated_at in conversations:
                            if (not isinstance(conversation_id, str)
                                    or type(revision) is not int or not 0 <= revision <= 1_000_000_000
                                    or type(updated_at) is not int or not 0 <= updated_at <= (1 << 62)):
                                raise DeviceSessionUnavailable("Malformed conversation snapshot")
                            _device(conversation_id)
                            messages = source.execute(
                                """SELECT position,role,content FROM device_messages
                                   WHERE conversation_id=? ORDER BY position LIMIT ?""",
                                (conversation_id, _MAX_MESSAGES + 1),
                            ).fetchall()
                            positions = range(max(0, revision * 2 - _MAX_MESSAGES), revision * 2)
                            if len(messages) != len(positions) or any(
                                type(pos) is not int or pos != expected or role != ("user" if pos % 2 == 0 else "assistant")
                                or not isinstance(text, str) or not 1 <= len(text) <= 4000
                                for expected, (pos, role, text) in zip(positions, messages)
                            ):
                                raise DeviceSessionUnavailable("Malformed or incomplete message snapshot")
                            target.execute("INSERT INTO device_conversations VALUES (?,?,?,?)",
                                           (conversation_id, owner_id, revision, updated_at))
                            target.executemany("INSERT INTO device_messages VALUES (?,?,?,?)",
                                               ((conversation_id, *row) for row in messages))
                finally:
                    target.close()
                # Link only a validated closed store; no existing path is replaced.
                os.link(staged, destination, follow_symlinks=False)
        finally:
            source.close()
    except (sqlite3.Error, UnicodeError) as exc:
        raise DeviceSessionUnavailable("Conversation snapshot could not be validated") from exc
    return len(conversations)
