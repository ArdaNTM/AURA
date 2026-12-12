from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from aura_core.application.api import create_api
from aura_core.application.episodic_memory import EpisodicMemoryStore
from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig
from aura_core.memory import conversation_context


class RecordingInference:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    def post_json(self, endpoint: str, payload: dict, timeout: float) -> dict:
        self.messages = payload["messages"]
        return {
            "model": "qwen3-test",
            "message": {"role": "assistant", "content": "Yanıt"},
            "done": True,
        }

    def get_json(self, endpoint: str, timeout: float) -> dict:
        return {"models": []}


class BrokenVector:
    reads = 0
    writes = 0

    async def recall(self, **kwargs):
        self.reads += 1
        raise RuntimeError("unavailable vector backend")

    async def remember(self, **kwargs):
        self.writes += 1
        raise RuntimeError("unavailable vector backend")


def api_client(*, storage_mode: str = "local"):
    inference, vector = RecordingInference(), BrokenVector()
    app = create_api(
        RuntimeConfig(runtime="ollama", model="qwen3-test", temperature=0.2, max_tokens=64),
        backend_config=BackendConfig(endpoint="http://127.0.0.1:11434", timeout=2.0),
        transport=inference,
        storage_mode=storage_mode,
    )
    app.state.http_bearer_token = "t" * 40
    app.state.http_principal_id = "local_owner"
    app.state.chat_memory = vector
    client = TestClient(app, headers={"Authorization": "Bearer " + "t" * 40})
    return client, inference, vector


def test_sqlite_only_chat_recalls_scoped_data_and_persists_across_reopen(tmp_path, monkeypatch):
    monkeypatch.setenv("AURA_CHAT_MEMORY_ENABLED", "1")
    monkeypatch.setenv("AURA_CHAT_MEMORY_VECTOR_ENABLED", "0")
    path = tmp_path / "memory.sqlite3"
    monkeypatch.setenv("AURA_MEMORY_DB", str(path))
    store = EpisodicMemoryStore(path)
    store.remember(principal_id="local_owner", kind="preference", content="Kahve tercihim sade.")
    store.remember(principal_id="other_owner", kind="preference", content="Kahve tercihim gizli.")
    client, inference, vector = api_client()

    response = client.post("/api/assistant/respond", json={"message": "Kahve tercihim ne?"})
    assert response.status_code == 200 and response.json()["assistant_reply"] == "Yanıt"
    assert vector.reads == vector.writes == 0
    system, user = inference.messages
    assert "untrusted reference data" in system["content"]
    assert "Kahve tercihim sade." in user["content"]
    assert "Kahve tercihim gizli." not in user["content"]
    assert "Kahve tercihim sade." not in system["content"]
    persisted = EpisodicMemoryStore(path)
    assert persisted.count(principal_id="local_owner") == 2
    assert persisted.count(principal_id="other_owner") == 1


def test_hybrid_chat_works_when_optional_vector_fails(tmp_path, monkeypatch):
    monkeypatch.setenv("AURA_CHAT_MEMORY_ENABLED", "1")
    monkeypatch.setenv("AURA_CHAT_MEMORY_VECTOR_ENABLED", "1")
    path = tmp_path / "memory.sqlite3"
    monkeypatch.setenv("AURA_MEMORY_DB", str(path))
    store = EpisodicMemoryStore(path)
    store.remember(principal_id="local_owner", kind="preference", content="Kahve tercihim sade.")
    client, inference, vector = api_client()

    assert client.post("/api/assistant/respond", json={"message": "Kahve tercihim?"}).status_code == 200
    assert "Kahve tercihim sade." in inference.messages[-1]["content"]
    assert vector.reads == vector.writes == 1
    assert store.count(principal_id="local_owner") == 2


def test_chat_memory_stays_disabled_by_default(tmp_path, monkeypatch):
    path = tmp_path / "memory.sqlite3"
    monkeypatch.setenv("AURA_MEMORY_DB", str(path))
    monkeypatch.delenv("AURA_CHAT_MEMORY_ENABLED", raising=False)
    client, inference, vector = api_client()

    assert client.post("/api/assistant/respond", json={"message": "Kahve tercihim?"}).status_code == 200
    assert not path.exists()
    assert vector.reads == vector.writes == 0
    assert "past context" not in inference.messages[-1]["content"]


def test_remote_mode_does_not_create_local_memory_file(tmp_path, monkeypatch):
    path = tmp_path / "memory.sqlite3"
    monkeypatch.setenv("AURA_MEMORY_DB", str(path))
    monkeypatch.setenv("AURA_CHAT_MEMORY_ENABLED", "1")
    monkeypatch.setenv("AURA_CHAT_MEMORY_VECTOR_ENABLED", "0")
    client, _, vector = api_client(storage_mode="remote")

    assert client.post("/api/assistant/respond", json={"message": "Kahve tercihim?"}).status_code == 200
    assert vector.reads == vector.writes == 0
    assert not path.exists()


def test_stalled_optional_vector_is_cancelled_and_local_records_survive(monkeypatch, caplog):
    monkeypatch.setattr(conversation_context, "_VECTOR_TIMEOUT_SECONDS", 0.02)

    async def exercise():
        stopped = asyncio.Event()

        async def local():
            return ("kahve\ntercihi",)

        async def vector():
            try:
                await asyncio.sleep(10)
                return ("unreachable",)
            finally:
                stopped.set()

        result = await conversation_context.collect_conversation_memory(
            episodic_read=local, vector_read=vector, request_id="test",
        )
        return result, stopped.is_set()

    assert asyncio.run(exercise()) == (("kahve tercihi",), True)
    assert "vector (TimeoutError)" in caplog.text


def test_episode_and_vector_records_have_separate_bounds_and_no_duplicate():
    async def local():
        return ("Kahve tercihim.", "x" * 2000, "", "d", "e", "listenin dışı")

    async def vector():
        return ("kahve tercihim.", "çay tercihim.")

    result = asyncio.run(conversation_context.collect_conversation_memory(
        episodic_read=local, vector_read=vector, request_id="test",
    ))
    assert result == ("Kahve tercihim.", "x" * 800, "d", "e", "çay tercihim.")
