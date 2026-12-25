from fastapi.testclient import TestClient

from aura_core.application.composition import create_composed_app
from aura_core.application.task_memory import TaskMemoryCoordinator
from aura_core.config.backend import BackendConfig
from aura_core.config.kernel import KernelConfig
from aura_core.config.logging import LoggingConfig
from aura_core.config.runtime import RuntimeConfig
from aura_core.kernel.permissions import AuthorizationDecision, AuthorizationLevel, PermissionPolicy
from aura_core.kernel.runtime import AuraKernel
from aura_core.mcp.gateway import MCPGateway
from aura_core.memory.episodic_mcp import CAPABILITIES, TASK_HISTORY_CAPABILITY
from aura_core.memory.hierarchical_memory import SQLiteEpisodicMemory


API = "/api/knowledge/local"
HEADERS = {"Authorization": "Bearer " + "t" * 40}


class NoNetwork:
    def get_json(self, *_args, **_kwargs):
        raise AssertionError("Knowledge view must be local")

    def post_json(self, *_args, **_kwargs):
        raise AssertionError("Knowledge view must not call a model")


def test_actual_kernel_gateway_isolates_personal_research_documents_and_task_notes(tmp_path, monkeypatch):
    monkeypatch.setenv("AURA_PERSONAL_HUB_ENABLED", "1")
    monkeypatch.setenv("AURA_MEMORY_DB", str(tmp_path / "memory.sqlite"))
    monkeypatch.setenv("AURA_STORAGE_MODE", "local")
    runtime = RuntimeConfig(model="Test", runtime="mock")
    backend = BackendConfig()
    kernel = AuraKernel(KernelConfig(runtime=runtime, backend=backend, logging=LoggingConfig()))
    kernel.bootstrap()
    kernel.start()
    try:
        gateway = MCPGateway(kernel.capability_registry, kernel.provider_registry,
                             kernel.permission_engine, event_bus=kernel.event_bus)
        app = create_composed_app(config=runtime, backend_config=backend, transport=NoNetwork(), kernel=kernel,
                                  gateway=gateway, permission_engine=kernel.permission_engine)
        app.state.http_bearer_token = "t" * 40
        app.state.http_principal_id = "alice"
        tasks = TaskMemoryCoordinator(SQLiteEpisodicMemory(tmp_path / "tasks.sqlite"))
        app.state.task_memory = tasks
        tasks.begin(principal_id="alice", task_id="a1", goal="alice-local")
        tasks.finish(principal_id="alice", task_id="a1", state="succeeded", summary="benign completion")
        tasks.begin(principal_id="bob", task_id="b1", goal="foreign task")
        app.state.episodic_memory.remember(principal_id="bob", kind="fact", content="foreign personal note",
                                           tags=("hub:personal",))
        app.state.episodic_memory.remember(principal_id="alice", kind="fact", content="unclassified secret")
        with TestClient(app) as client:
            assert client.get(API + "/records?category=personal").status_code == 401
            assert client.get(API + "/records?category=personal", headers=HEADERS).status_code == 403
            assert client.get(API + "/tasks/a1", headers=HEADERS).status_code == 403
            for capability, scope, level in (
                (CAPABILITIES["remember"], "memory/episodic/alice", AuthorizationLevel.WRITE),
                (CAPABILITIES["recall"], "memory/episodic/alice", AuthorizationLevel.READ),
                (TASK_HISTORY_CAPABILITY, "memory/task-history/alice", AuthorizationLevel.READ),
            ):
                kernel.permission_engine.add_policy(PermissionPolicy(
                    "hub." + capability, "1", "alice", capability, capability, scope,
                    level, AuthorizationDecision.ALLOW,
                ))
            for category in ("personal", "research", "document"):
                draft = {"category": category, "text": "record-" + category}
                assert client.post(API + "/records", headers=HEADERS, json=draft).status_code == 409
                saved = client.post(API + "/records", headers=HEADERS, json={**draft, "confirmed": True})
                assert saved.status_code == 201
                found = client.get(API + f"/records?category={category}", headers=HEADERS)
                assert [row["preview"] for row in found.json()["hits"]] == [draft["text"]]
                assert found.headers["Cache-Control"] == "private, no-store"
                assert all(row["untrusted"] for row in found.json()["hits"])
            personal = client.get(API + "/records?category=personal&query=secret", headers=HEADERS)
            assert personal.json()["hits"] == []
            task_result = client.get(API + "/tasks/a1", headers=HEADERS).json()
            assert [row["content"] for row in task_result["hits"]] == ["benign completion", "Task started: alice-local"]
            assert client.get(API + "/tasks/b1", headers=HEADERS).json()["hits"] == []
            kernel.permission_engine.revoke_policy("hub." + CAPABILITIES["recall"])
            assert client.get(API + "/records?category=personal", headers=HEADERS).status_code == 403
            assert client.get(API + "/tasks/a1", headers=HEADERS).status_code == 200
    finally:
        kernel.stop()
