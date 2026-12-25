from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aura_core.application.device_conversations import ConversationConflict, DeviceConversationStore, DeviceSessionInactive
from aura_core.application.device_session_api import configure_device_sessions
from aura_core.security.device_sessions import DeviceSessionStore, initialize_device_store


def test_cross_device_history_uses_owner_and_server_conversation_identity(tmp_path: Path):
    root = tmp_path / "device-sessions"
    root.mkdir(mode=0o700)
    path = root / "state.db"
    initialize_device_store(path)
    sessions = DeviceSessionStore(path)
    ipad, iphone, foreign = (
        sessions.issue(owner_id=owner, device_id=str(uuid4()), ttl_seconds=120)
        for owner in ("arda", "arda", "other")
    )
    app = FastAPI()
    configure_device_sessions(app, str(path))
    client = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 12500))
    def headers(issued):
        return {"Authorization": "Bearer " + issued.token}
    created = client.post("/device/v1/conversations", headers=headers(ipad))
    assert created.status_code == 201
    id = created.json()["id"]
    assert id not in {ipad.session.device_id, iphone.session.device_id, ipad.session.id}
    route = f"/device/v1/conversations/{id}"
    assert client.get(route, headers=headers(foreign)).status_code == 404
    assert client.get(f"/device/v1/conversations/{ipad.session.device_id}", headers=headers(ipad)).status_code == 404
    store = DeviceConversationStore(sessions)
    for i in range(5):
        assert store.append_exchange(ipad.session, id, i, f"istek {i}", f"yanıt {i}") == i + 1
    assert len(store.read(iphone.session, id).assistant_history()) == 8
    with pytest.raises(ConversationConflict):
        store.append_exchange(iphone.session, id, 0, "geç", "eski yanıt")
    got = client.get(route, headers=headers(iphone))
    assert got.status_code == 200 and got.headers["Cache-Control"] == "no-store"
    assert got.json()["messages"][-1] == {"role": "assistant", "content": "yanıt 4"}
    assert client.get("/device/v1/conversations", headers=headers(foreign)).json() == {"conversations": []}
    assert sessions.revoke(owner_id="arda", device_id=ipad.session.device_id)
    with pytest.raises(DeviceSessionInactive):
        store.append_exchange(ipad.session, id, 5, "geç", "iptal edilmiş yanıt")
    assert client.get(route, headers=headers(iphone)).json()["revision"] == 5
    assert client.get(route, headers=headers(ipad)).status_code == 401
    assert client.post(route, headers=headers(iphone), json={"role": "assistant"}).status_code == 405
