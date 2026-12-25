"""Opt-in local registry for short-lived, per-device mobile chat sessions."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time
from typing import Callable, Iterator
from uuid import UUID, uuid4

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_OWNER = re.compile(r"[A-Za-z0-9_.@-]{1,128}\Z")
_MAX_TTL = 8 * 60 * 60

_SCHEMA = """
CREATE TABLE sessions (
    digest BLOB PRIMARY KEY NOT NULL,
    session_id TEXT UNIQUE NOT NULL,
    owner_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0 CHECK(revoked IN (0, 1))
);
CREATE INDEX session_device ON sessions(owner_id, device_id, revoked);
CREATE TABLE session_clock (singleton INTEGER PRIMARY KEY CHECK(singleton = 1), floor INTEGER NOT NULL);
INSERT INTO session_clock VALUES (1, 0);
PRAGMA user_version=1;
"""


_CONVERSATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS device_conversations (
    id TEXT PRIMARY KEY NOT NULL,
    owner_id TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS device_conversation_owner ON device_conversations(owner_id, updated_at);
CREATE TABLE IF NOT EXISTS device_messages (
    conversation_id TEXT NOT NULL REFERENCES device_conversations(id),
    position INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
    content TEXT NOT NULL CHECK(length(content) BETWEEN 1 AND 4000),
    PRIMARY KEY (conversation_id, position)
);
"""


class DeviceSessionUnavailable(RuntimeError):
    """The configured session store is not safely available."""


@dataclass(frozen=True, slots=True)
class DeviceSession:
    id: str
    owner_id: str
    device_id: str
    expires_at: int


@dataclass(frozen=True, slots=True)
class IssuedDeviceSession:
    session: DeviceSession
    token: str = field(repr=False)


def _device(value: str) -> str:
    parsed = UUID(value)
    if parsed.version != 4 or str(parsed) != value:
        raise ValueError("Expected a canonical device UUID")
    return value


def _digest(token: str) -> bytes:
    return sha256(token.encode("ascii")).digest()


def require_private_device_directory(path: Path) -> None:
    if os.name != "posix" or not path.is_absolute() or path.resolve(strict=True) != path:
        raise DeviceSessionUnavailable("A private POSIX path is required")
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o700:
        raise DeviceSessionUnavailable("The candidate directory is not private")


def _private_file(path: Path) -> None:
    require_private_device_directory(path.parent)
    metadata = path.lstat()
    if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_nlink != 1):
        raise DeviceSessionUnavailable("The candidate file is not private")


def initialize_device_store(path: Path) -> None:
    """Explicit local provisioning only; the server never calls this."""
    require_private_device_directory(path.parent)
    handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(handle)
    with sqlite3.connect(path) as database:
        database.executescript(_SCHEMA + _CONVERSATION_SCHEMA)


def prepare_device_history(path: Path) -> None:
    """Optional offline schema extension for previously provisioned candidates."""
    _private_file(path)
    conn = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=1)
    try:
        if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise DeviceSessionUnavailable("The session store is not provisioned")
        with conn:
            conn.executescript("BEGIN IMMEDIATE; " + _CONVERSATION_SCHEMA + "COMMIT;")
    finally:
        conn.close()


class DeviceSessionStore:
    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time):
        self._path = path
        self._clock = clock

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        try:
            _private_file(self._path)
            conn = sqlite3.connect(self._path.as_uri() + "?mode=rw", uri=True, timeout=1)
            try:
                conn.row_factory = sqlite3.Row
                if conn.execute("PRAGMA user_version").fetchone()[0] != 1:
                    raise DeviceSessionUnavailable("The session store is not provisioned")
                conn.execute("BEGIN IMMEDIATE")
                with conn:
                    yield conn
            finally:
                conn.close()
        except (OSError, sqlite3.Error) as exc:
            raise DeviceSessionUnavailable("The device session store is unavailable") from exc

    def _now(self, conn: sqlite3.Connection) -> int:
        try:
            observed = int(self._clock())
        except (ValueError, OverflowError) as exc:
            raise DeviceSessionUnavailable("Session time is unavailable") from exc
        if not 0 <= observed <= (1 << 62):
            raise DeviceSessionUnavailable("Session time is unavailable")
        row = conn.execute("SELECT floor FROM session_clock WHERE singleton=1").fetchone()
        if row is None:
            raise DeviceSessionUnavailable("Session time state is unavailable")
        now = max(observed, row["floor"])
        if now != row["floor"]:
            conn.execute("UPDATE session_clock SET floor=? WHERE singleton=1", (now,))
        return now

    def issue(self, *, owner_id: str, device_id: str, ttl_seconds: int) -> IssuedDeviceSession:
        if not _OWNER.fullmatch(owner_id) or type(ttl_seconds) is not int or not 30 <= ttl_seconds <= _MAX_TTL:
            raise ValueError("Invalid owner or session duration")
        device_id = _device(device_id)
        token = secrets.token_urlsafe(32)
        with self._transaction() as conn:
            now = self._now(conn)
            conn.execute("UPDATE sessions SET revoked=1 WHERE owner_id=? AND device_id=? AND revoked=0",
                         (owner_id, device_id))
            entry = DeviceSession(str(uuid4()), owner_id, device_id, now + ttl_seconds)
            conn.execute("INSERT INTO sessions(digest, session_id, owner_id, device_id, expires_at) VALUES (?, ?, ?, ?, ?)",
                         (_digest(token), entry.id, entry.owner_id, entry.device_id, entry.expires_at))
        return IssuedDeviceSession(entry, token)

    def verify(self, token: str) -> DeviceSession | None:
        if not _TOKEN.fullmatch(token):
            return None
        with self._transaction() as conn:
            now = self._now(conn)
            row = conn.execute(
                "SELECT session_id, owner_id, device_id, expires_at FROM sessions "
                "WHERE digest=? AND revoked=0 AND expires_at>?",
                (_digest(token), now),
            ).fetchone()
            return DeviceSession(*row) if row is not None else None

    def revoke(self, *, owner_id: str, device_id: str) -> bool:
        with self._transaction() as conn:
            self._now(conn)
            return conn.execute(
                "UPDATE sessions SET revoked=1 WHERE owner_id=? AND device_id=? AND revoked=0",
                (owner_id, _device(device_id)),
            ).rowcount > 0
