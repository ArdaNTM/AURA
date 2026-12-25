"""Server-owned conversation identity and bounded role/content history."""
from __future__ import annotations

from dataclasses import dataclass
import sqlite3
from uuid import uuid4

from aura_core.security.device_sessions import DeviceSession, DeviceSessionStore

MOBILE_HISTORY_LIMIT = 8
_MAX_MESSAGES = 80
_MAX_CONVERSATIONS = 100

class DeviceSessionInactive(RuntimeError):
    """The device session ceased to be active before the operation."""


class ConversationMissing(LookupError):
    """The conversation does not exist in this owner's scope."""


class ConversationConflict(ValueError):
    """The revision changed or the owner's bounded inventory is full."""


@dataclass(frozen=True, slots=True)
class ConversationHistory:
    id: str
    revision: int
    messages: tuple[tuple[str, str], ...]

    def assistant_history(self) -> list[dict[str, str]]:
        return [{"role": role, "content": content} for role, content in self.messages[-MOBILE_HISTORY_LIMIT:]]


class DeviceConversationStore:
    def __init__(self, sessions: DeviceSessionStore):
        self._sessions = sessions

    def _active(self, conn: sqlite3.Connection, device: DeviceSession) -> None:
        now = self._sessions._now(conn)
        if conn.execute(
            "SELECT 1 FROM sessions WHERE session_id=? AND owner_id=? AND device_id=? AND revoked=0 AND expires_at>?",
            (device.id, device.owner_id, device.device_id, now),
        ).fetchone() is None:
            raise DeviceSessionInactive("Device session is no longer active")

    @staticmethod
    def _require_conversation(conn: sqlite3.Connection, device: DeviceSession, id: str) -> sqlite3.Row:
        current = conn.execute("SELECT id, revision FROM device_conversations WHERE id=? AND owner_id=?",
                               (id, device.owner_id)).fetchone()
        if current is None:
            raise ConversationMissing()
        return current

    def create(self, device: DeviceSession) -> ConversationHistory:
        with self._sessions._transaction() as conn:
            self._active(conn, device)
            if conn.execute("SELECT COUNT(*) FROM device_conversations WHERE owner_id=?", (device.owner_id,)).fetchone()[0] >= _MAX_CONVERSATIONS:
                raise ConversationConflict("Conversation inventory limit reached")
            id = str(uuid4())
            conn.execute("INSERT INTO device_conversations(id, owner_id, updated_at) VALUES (?, ?, ?)",
                         (id, device.owner_id, self._sessions._now(conn)))
            return ConversationHistory(id, 0, ())

    def list(self, device: DeviceSession) -> list[dict[str, str | int]]:
        with self._sessions._transaction() as conn:
            self._active(conn, device)
            rows = conn.execute("SELECT id, revision, updated_at FROM device_conversations WHERE owner_id=? "
                                "ORDER BY updated_at DESC, revision DESC, id LIMIT ?",
                                (device.owner_id, _MAX_CONVERSATIONS)).fetchall()
            return [dict(row) for row in rows]

    def read(self, device: DeviceSession, id: str) -> ConversationHistory:
        with self._sessions._transaction() as conn:
            self._active(conn, device)
            current = self._require_conversation(conn, device, id)
            rows = conn.execute("SELECT role, content FROM device_messages WHERE conversation_id=? ORDER BY position",
                                (id,)).fetchall()
            return ConversationHistory(id, current["revision"], tuple(tuple(row) for row in rows))

    def append_exchange(self, device: DeviceSession, id: str, expected_revision: int,
                        message: str, reply: str) -> int:
        """Trusted assistant caller only; clients cannot write the assistant role."""
        if not (1 <= len(message) <= 4000 and 1 <= len(reply) <= 4000):
            raise ValueError("Invalid conversation content")
        with self._sessions._transaction() as conn:
            self._active(conn, device)
            current = self._require_conversation(conn, device, id)
            if current["revision"] != expected_revision:
                raise ConversationConflict("Conversation changed before reply completed")
            revision = expected_revision + 1
            position = expected_revision * 2
            conn.executemany("INSERT INTO device_messages VALUES (?, ?, ?, ?)",
                             [(id, position, "user", message), (id, position + 1, "assistant", reply)])
            conn.execute("DELETE FROM device_messages WHERE conversation_id=? AND position<?",
                         (id, max(0, revision * 2 - _MAX_MESSAGES)))
            conn.execute("UPDATE device_conversations SET revision=?, updated_at=? WHERE id=? AND owner_id=?",
                         (revision, self._sessions._now(conn), id, device.owner_id))
            return revision
