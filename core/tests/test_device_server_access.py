from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from aura_core.application.api import create_api
from aura_core.config.backend import BackendConfig
from aura_core.config.runtime import RuntimeConfig
from aura_core.security.device_sessions import DeviceSessionStore, initialize_device_store


def test_server_handles_mobile_chat_and_owner_task_without_desktop(monkeypatch, tmp_path: Path):
    root = tmp_path / "device-sessions"
    root.mkdir(mode=0o700)
    db = root / "state.db"
    initialize_device_store(db)
    store = DeviceSessionStore(db)
    pad, phone, foreign = (
        store.issue(owner_id=owner, device_id=str(uuid4()), ttl_seconds=120)
        for owner in ("local_owner", "local_owner", "foreign_owner")
    )
    monkeypatch.setenv("AURA_DEVICE_SESSIONS_DB", str(db))
    monkeypatch.setenv("AURA_CHAT_MEMORY_ENABLED", "0")

    class Transport:
        def __init__(self):
            self.inputs = []

        def post_json(self, endpoint, payload, *args, **kwargs):
            self.inputs.append(payload)
            return {"message": {"content": "Sunucudan bir yanıt."}, "done": True, "done_reason": "stop"}

        def get_json(self, *args, **kwargs):
            return {"models": []}

    class Tasks:
        def get_for_owner(self, key, owner):
            if key != "existing-task" or owner != "local_owner":
                raise KeyError(key)
            return SimpleNamespace(state="succeeded", provider="PRIVATE_PROVIDER_PAYLOAD")

    class NoControl:
        def start(self):
            raise AssertionError("Mobile chat must never invoke owner-only controls")

    adapter = Transport()
    app = create_api(RuntimeConfig(runtime="ollama", model="test"),
                     backend_config=BackendConfig(endpoint="http://127.0.0.1:11435"),
                     transport=adapter, task_service=Tasks())
    app.state.continuous_evolution = NoControl()
    client = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 12500))

    def bearer(device):
        return {"Authorization": f"Bearer {device.token}"}

    response = client.get("/device/v1/capabilities", headers=bearer(phone))
    assert response.json()["desktop_hardware"] == "not_connected"
    unavailable = client.post("/device/v1/chat", headers=bearer(phone),
                              json={"message": "Ekranı göster", "requires_desktop": True})
    assert unavailable.status_code == 409 and unavailable.json()["detail"] == "desktop_not_connected"
    assert adapter.inputs == []

    first = client.post("/device/v1/chat", headers=bearer(pad), json={"message": "Mavi ajandayı konuşalım."})
    assert first.status_code == 200 and first.json()["revision"] == 1
    conversation = first.json()["conversation_id"]
    second = client.post("/device/v1/chat", headers=bearer(phone),
                         json={"message": "Nerede kalmıştık?", "conversation_id": conversation})
    assert second.status_code == 200 and second.json()["revision"] == 2
    assert "Mavi ajandayı" in adapter.inputs[-1]["messages"][-1]["content"]
    assert client.post("/device/v1/chat", headers=bearer(foreign),
                       json={"message": "Geçmiş", "conversation_id": conversation}).status_code == 404
    assert client.post("/device/v1/chat", headers=bearer(pad),
                       json={"message": "x", "owner_id": "foreign_owner"}).status_code == 422

    task_path = "/device/v1/tasks/existing-task"
    assert client.get(task_path, headers=bearer(phone)).json() == {"task_id": "existing-task", "state": "succeeded"}
    assert client.get(task_path, headers=bearer(foreign)).status_code == 404
    assert client.post(task_path, headers=bearer(pad)).status_code == 405

    request = client.post("/device/v1/chat", headers=bearer(pad),
                          json={"message": "Sürekli kendini geliştirme modunu başlat."})
    assert request.status_code == 200
    assert "This mobile chat cannot control" in adapter.inputs[-1]["messages"][0]["content"]
