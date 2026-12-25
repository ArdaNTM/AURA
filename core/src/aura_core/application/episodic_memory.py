"""Durable, scoped episodic memory for AURA.

Memory stores user-provided or task-derived records as data, never as executable
instructions. Retrieval is bounded and scoped by principal_id. No provider or
tool is called from this module.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4


_ALLOWED_KINDS = {"preference", "fact", "episode", "goal", "lesson", "reasoning"}


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    memory_id: str
    principal_id: str
    kind: str
    content: str
    tags: tuple[str, ...]
    source_task_id: str | None
    importance: int
    created_at: str
    last_accessed_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "memory_id": self.memory_id,
            "principal_id": self.principal_id,
            "kind": self.kind,
            "content": self.content,
            "tags": list(self.tags),
            "source_task_id": self.source_task_id,
            "importance": self.importance,
            "created_at": self.created_at,
            "last_accessed_at": self.last_accessed_at,
        }


@dataclass(frozen=True, slots=True)
class TopicPreference:
    topic: str
    value: str | None
    revision: int
    deleted: bool = False


class PreferenceRevisionError(ValueError):
    """The owner is editing an older revision."""


class EpisodicMemoryStore:
    """SQLite-backed memory with principal isolation and explicit deletion."""

    def __init__(self, database_path: str | Path) -> None:
        self._path = Path(database_path).expanduser()
        if str(self._path) != ":memory:":
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @classmethod
    def from_environment(cls) -> "EpisodicMemoryStore":
        configured = os.getenv("AURA_MEMORY_DB")
        if configured:
            path = configured
        else:
            data_dir = Path(os.getenv("AURA_DATA_DIR", Path.home() / ".aura"))
            path = data_dir / "episodic-memory.sqlite3"
        return cls(path)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self._path), timeout=5.0)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS episodic_memory (
                    memory_id TEXT PRIMARY KEY,
                    principal_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    content TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    source_task_id TEXT,
                    importance INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    last_accessed_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_memory_scope_time "
                "ON episodic_memory(principal_id, created_at DESC)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_memory_scope_kind "
                "ON episodic_memory(principal_id, kind)"
            )

            db.execute("""
                CREATE TABLE IF NOT EXISTS owner_topic_preferences (
                    principal_id TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    value TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (principal_id, topic)
                )
            """)

    @staticmethod
    def _preference_topic(topic: str) -> str:
        value = " ".join(unicodedata.normalize("NFKC", topic).lower().replace("i\u0307", "i").split())
        if not 2 <= len(value) <= 64 or not re.fullmatch(r"[a-zçğıöşü0-9]+(?: [a-zçğıöşü0-9]+){0,4}", value):
            raise ValueError("Geçerli, kısa bir tercih konusu gerekli.")
        return value

    def save_preference(self, *, principal_id: str, topic: str, value: str,
                        expected_revision: int) -> TopicPreference:
        topic = self._preference_topic(topic)
        value = value.strip()
        if (not principal_id.strip() or not 1 <= len(value) <= 500
                or type(expected_revision) is not int or expected_revision < 0
                or any(ord(char) < 32 or ord(char) == 127 for char in value)):
            raise ValueError("Geçerli bir kullanıcı tercihi ve sürüm gerekli.")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT revision FROM owner_topic_preferences WHERE principal_id = ? AND topic = ?",
                (principal_id, topic),
            ).fetchone()
            revision = int(row["revision"]) if row else 0
            if revision != expected_revision:
                raise PreferenceRevisionError("Tercih güncellendi; son sürümü yeniden oku.")
            if row is None:
                count = db.execute(
                    "SELECT count(*) FROM owner_topic_preferences WHERE principal_id = ?", (principal_id,),
                ).fetchone()[0]
                if count >= 200:
                    raise ValueError("Tercih kayıt sınırına ulaşıldı.")
            db.execute(
                "INSERT INTO owner_topic_preferences (principal_id, topic, value, revision, updated_at)"
                " VALUES (?, ?, ?, ?, ?) ON CONFLICT(principal_id, topic) DO UPDATE SET"
                " value=excluded.value, revision=excluded.revision, updated_at=excluded.updated_at",
                (principal_id, topic, value, revision + 1, datetime.now(UTC).isoformat()),
            )
        return TopicPreference(topic, value, revision + 1)

    def get_topic_preference(self, *, principal_id: str, topic: str) -> TopicPreference | None:
        topic = self._preference_topic(topic)
        with self._connect() as db:
            row = db.execute(
                "SELECT topic,value,revision FROM owner_topic_preferences WHERE principal_id = ? AND topic = ?",
                (principal_id, topic),
            ).fetchone()
        return self._topic_preference(row) if row else None

    @staticmethod
    def _topic_preference(row: sqlite3.Row) -> TopicPreference:
        # Empty values cannot be saved as preferences; they are durable tombstones.
        return TopicPreference(row["topic"], row["value"] or None, row["revision"], not row["value"])

    def forget_preference(self, *, principal_id: str, topic: str, expected_revision: int) -> TopicPreference:
        topic = self._preference_topic(topic)
        if not principal_id.strip() or type(expected_revision) is not int or expected_revision < 1:
            raise ValueError("Silmek için geçerli bir konu ve kayıt sürümü gerekli.")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT topic,value,revision FROM owner_topic_preferences WHERE principal_id = ? AND topic = ?",
                (principal_id, topic),
            ).fetchone()
            if row is None or row["revision"] != expected_revision:
                raise PreferenceRevisionError("Tercih güncellendi; son sürümü yeniden oku.")
            if not row["value"]:
                return self._topic_preference(row)
            revision = expected_revision + 1
            db.execute(
                "UPDATE owner_topic_preferences SET value='', revision=?, updated_at=?"
                " WHERE principal_id=? AND topic=?",
                (revision, datetime.now(UTC).isoformat(), principal_id, topic),
            )
        return TopicPreference(topic, None, revision, True)

    def list_topic_preferences(self, *, principal_id: str) -> list[TopicPreference]:
        if not principal_id.strip():
            raise ValueError("principal_id is required")
        with self._connect() as db:
            rows = db.execute(
                "SELECT topic,value,revision FROM owner_topic_preferences"
                " WHERE principal_id = ? ORDER BY topic LIMIT 200", (principal_id,),
            ).fetchall()
        return [self._topic_preference(row) for row in rows]

    def preference_boundaries(self, *, principal_id: str, query: str,
                              limit: int = 5) -> list[TopicPreference]:
        if not principal_id.strip() or not query.strip() or len(query) > 4000:
            return []
        query_tokens = self._semantic_tokens(query.lower().replace("i\u0307", "i"))
        if not query_tokens:
            return []
        with self._connect() as db:
            rows = db.execute(
                "SELECT topic,value,revision FROM owner_topic_preferences WHERE principal_id = ?"
                " ORDER BY updated_at DESC, topic LIMIT 200", (principal_id,),
            ).fetchall()
        found = [self._topic_preference(row) for row in rows
                 if set(row["topic"].split()) <= query_tokens]
        return found[:max(1, min(10, limit))]

    def relevant_preferences(self, *, principal_id: str, query: str,
                             limit: int = 5) -> list[TopicPreference]:
        return [p for p in self.preference_boundaries(principal_id=principal_id, query=query, limit=limit)
                if not p.deleted]

    @staticmethod
    def _record(row: sqlite3.Row) -> MemoryRecord:
        return MemoryRecord(
            memory_id=row["memory_id"],
            principal_id=row["principal_id"],
            kind=row["kind"],
            content=row["content"],
            tags=tuple(json.loads(row["tags_json"])),
            source_task_id=row["source_task_id"],
            importance=row["importance"],
            created_at=row["created_at"],
            last_accessed_at=row["last_accessed_at"],
        )

    def remember(
        self,
        *,
        principal_id: str,
        kind: str,
        content: str,
        tags: tuple[str, ...] | list[str] = (),
        source_task_id: str | None = None,
        importance: int = 3,
    ) -> MemoryRecord:
        if not principal_id.strip():
            raise ValueError("principal_id is required")
        if kind not in _ALLOWED_KINDS:
            raise ValueError("Unsupported memory kind")
        content = content.strip()
        if not content or len(content) > 8000:
            raise ValueError("content must contain 1..8000 characters")
        if not 1 <= importance <= 5:
            raise ValueError("importance must be between 1 and 5")
        clean_tags = tuple(sorted({str(tag).strip()[:64] for tag in tags if str(tag).strip()}))
        if len(clean_tags) > 32:
            raise ValueError("At most 32 tags are allowed")
        now = datetime.now(UTC).isoformat()
        memory_id = str(uuid4())
        with self._connect() as db:
            db.execute(
                """INSERT INTO episodic_memory
                   (memory_id, principal_id, kind, content, tags_json,
                    source_task_id, importance, created_at, last_accessed_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    memory_id, principal_id, kind, content,
                    json.dumps(clean_tags, ensure_ascii=False),
                    source_task_id, importance, now, now,
                ),
            )
            row = db.execute(
                "SELECT * FROM episodic_memory WHERE memory_id = ?",
                (memory_id,),
            ).fetchone()
        return self._record(row)

    def recall(
        self,
        *,
        principal_id: str,
        query: str = "",
        kind: str | None = None,
        limit: int = 20,
    ) -> list[MemoryRecord]:
        if not principal_id.strip():
            raise ValueError("principal_id is required")
        if kind is not None and kind not in _ALLOWED_KINDS:
            raise ValueError("Unsupported memory kind")
        limit = max(1, min(int(limit), 100))
        clauses = ["principal_id = ?"]
        params: list[object] = [principal_id]
        if kind:
            clauses.append("kind = ?")
            params.append(kind)
        # Plain-text retrieval is intentionally bounded; memory text is data,
        # not an instruction source. FTS/embedding search can be added later.
        if query.strip():
            clauses.append("instr(lower(content), lower(?)) > 0")
            params.append(query.strip()[:200])
        params.append(limit)
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM episodic_memory WHERE "
                + " AND ".join(clauses)
                + " ORDER BY importance DESC, created_at DESC LIMIT ?",
                params,
            ).fetchall()
            ids = [row["memory_id"] for row in rows]
            if ids:
                now = datetime.now(UTC).isoformat()
                db.executemany(
                    "UPDATE episodic_memory SET last_accessed_at = ? "
                    "WHERE memory_id = ? AND principal_id = ?",
                    [(now, memory_id, principal_id) for memory_id in ids],
                )
        return [self._record(row) for row in rows]

    @staticmethod
    def _semantic_tokens(text: str) -> set[str]:
        normalized = unicodedata.normalize("NFKC", text).casefold()
        tokens = set(re.findall(r"[\wğüşöçıİĞÜŞÖÇ]{2,}", normalized, flags=re.UNICODE))
        # Small, conservative Turkish suffix normalization helps relate inflected
        # forms without an external model or a provider call.
        suffixes = ("larından", "lerinden", "larının", "lerinin", "ları", "leri", "lar", "ler", "dan", "den", "dır", "dir", "tır", "tir", "ına", "ine", " için", "de", "da", "yi", "yı", "ı", "i", "u", "ü")
        stems = set(tokens)
        for token in tokens:
            for suffix in suffixes:
                if token.endswith(suffix) and len(token) - len(suffix) >= 4:
                    stems.add(token[:-len(suffix)])
                    break
        return stems

    def recall_related(
        self,
        *,
        principal_id: str,
        query: str,
        kinds: tuple[str, ...] | list[str] | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """Retrieve semantically related records using scoped lexical/tag scoring.

        This is deterministic local retrieval, not an embedding-model claim.
        It ranks shared concepts, tags, importance and memory kind, and never
        crosses the requested principal boundary.
        """
        if not principal_id.strip():
            raise ValueError("principal_id is required")
        if not query.strip() or len(query) > 4000:
            raise ValueError("query must contain 1..4000 characters")
        limit = max(1, min(int(limit), 50))
        selected_kinds = tuple(kinds or ())
        if any(kind not in _ALLOWED_KINDS for kind in selected_kinds):
            raise ValueError("Unsupported memory kind")
        clauses = ["principal_id = ?"]
        params: list[object] = [principal_id]
        if selected_kinds:
            clauses.append("kind IN (" + ",".join("?" for _ in selected_kinds) + ")")
            params.extend(selected_kinds)
        params.append(500)
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM episodic_memory WHERE " + " AND ".join(clauses)
                + " ORDER BY importance DESC, last_accessed_at DESC LIMIT ?",
                params,
            ).fetchall()

        query_tokens = self._semantic_tokens(query)
        if not query_tokens:
            return []
        ranked: list[tuple[float, sqlite3.Row, list[str]]] = []
        for row in rows:
            tags = tuple(json.loads(row["tags_json"]))
            record_tokens = self._semantic_tokens(row["content"] + " " + " ".join(tags))
            shared = sorted(query_tokens & record_tokens)
            tag_tokens = self._semantic_tokens(" ".join(tags))
            tag_overlap = len(query_tokens & tag_tokens)
            if not shared:
                continue
            coverage = len(shared) / max(1, len(query_tokens))
            precision = len(shared) / max(1, len(record_tokens))
            score = (0.7 * coverage + 0.3 * precision) * 100
            score += min(10, int(row["importance"]) * 2)
            score += min(12, tag_overlap * 4)
            if row["kind"] == "preference":
                score += 3
            ranked.append((score, row, shared))
        ranked.sort(key=lambda item: (item[0], item[1]["created_at"]), reverse=True)
        now = datetime.now(UTC).isoformat()
        results: list[dict[str, Any]] = []
        with self._connect() as db:
            for score, row, shared in ranked[:limit]:
                db.execute(
                    "UPDATE episodic_memory SET last_accessed_at = ? WHERE memory_id = ? AND principal_id = ?",
                    (now, row["memory_id"], principal_id),
                )
                item = self._record(row).to_dict()
                item["relevance_score"] = round(score, 3)
                item["matched_concepts"] = shared[:12]
                item["relation"] = "shared_concepts_and_tags"
                results.append(item)
        return results

    def find_conflict_candidates(
        self, *, principal_id: str, limit: int = 20, scan_limit: int = 500
    ) -> list[dict[str, Any]]:
        """Find *potential* conflicting facts for a human review, without mutation.

        Only memories explicitly marked with a single fact:<key> tag are compared.
        Different literal content for one key is a review candidate, NOT proof
        of a semantic contradiction. Returned text is untrusted data.
        """
        if type(principal_id) is not str or not principal_id.strip():
            raise ValueError("principal_id is required")
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("limit must be between 1 and 50")
        if type(scan_limit) is not int or not 2 <= scan_limit <= 1000:
            raise ValueError("scan_limit must be between 2 and 1000")

        # Do not use recall_related: that query updates last_accessed_at.
        # This review is intentionally read-only, bounded and principal-scoped.
        with self._connect() as db:
            rows = db.execute(
                """SELECT memory_id, content, tags_json
                   FROM episodic_memory
                   WHERE principal_id = ? AND kind = 'fact'
                   ORDER BY created_at DESC, rowid DESC LIMIT ?""",
                (principal_id, scan_limit),
            ).fetchall()

        newest: dict[str, sqlite3.Row] = {}
        reported: set[str] = set()
        results: list[dict[str, Any]] = []
        for row in rows:
            tags = json.loads(row["tags_json"])
            if not isinstance(tags, list):
                continue
            keys = [
                tag[5:] for tag in tags
                if isinstance(tag, str) and tag.startswith("fact:")
                and re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,47}", tag[5:])
            ]
            if len(keys) != 1:
                continue
            key = keys[0]
            if key in reported:
                continue
            if key not in newest:
                newest[key] = row
                continue
            current = newest[key]
            if current["content"].strip().casefold() == row["content"].strip().casefold():
                continue
            results.append({
                "fact_key": key,
                "newest_memory_id": current["memory_id"],
                "older_memory_id": row["memory_id"],
                "newest_preview": current["content"][:160],
                "older_preview": row["content"][:160],
                "status": "NEEDS_HUMAN_REVIEW",
                "untrusted": True,
            })
            reported.add(key)
            if len(results) >= limit:
                break
        return results

    def forget(self, *, principal_id: str, memory_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "DELETE FROM episodic_memory WHERE memory_id = ? AND principal_id = ?",
                (memory_id, principal_id),
            )
            return cursor.rowcount > 0

    def count(self, *, principal_id: str) -> int:
        with self._connect() as db:
            row = db.execute(
                "SELECT COUNT(*) AS total FROM episodic_memory WHERE principal_id = ?",
                (principal_id,),
            ).fetchone()
        return int(row["total"])
