from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from aura_core.application.api import create_api
from aura_core.application.device_conversations import DeviceConversationStore
from aura_core.config.runtime import RuntimeConfig
from aura_core.security.device_recovery import restore_device_history
from aura_core.security.device_sessions import DeviceSessionStore, DeviceSessionUnavailable, initialize_device_store

pytestmark = pytest.mark.skipif(__import__("os").name != "posix", reason="Device-store private POSIX path required")


def _client(path, monkeypatch, recovery="off"):
    monkeypatch.setenv("AURA_DEVICE_SESSIONS_DB", str(path))
    monkeypatch.setenv("AURA_DEVICE_SESSIONS_RECOVERY", recovery)
    app = create_api(RuntimeConfig(model="Test", runtime="mock"))
    return TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 12500))


def _private(path: Path):
    path.mkdir(mode=0o700)
    return path


def test_declared_restore_retains_only_selected_history_without_reactivating_old_sessions(tmp_path, monkeypatch):
    stage = _private(tmp_path / "device")
    original, recovered = stage / "old.sqlite", stage / "fresh.sqlite"
    initialize_device_store(original)
    store = DeviceSessionStore(original)
    alice_device, alice_other = str(uuid4()), str(uuid4())
    revoked = store.issue(owner_id="alice", device_id=alice_device, ttl_seconds=600)
    old = store.issue(owner_id="alice", device_id=alice_other, ttl_seconds=600)
    foreign = store.issue(owner_id="bob", device_id=str(uuid4()), ttl_seconds=600)
    history = DeviceConversationStore(store)
    record = history.create(old.session)
    history.append_exchange(old.session, record.id, 0, "local question", "local reply")
    foreign_record = history.create(foreign.session)
    history.append_exchange(foreign.session, foreign_record.id, 0, "private question", "private reply")
    assert store.revoke(owner_id="alice", device_id=alice_device)
    old_header = {"Authorization": "Bearer " + old.token}
    revoked_header = {"Authorization": "Bearer " + revoked.token}

    with _client(original, monkeypatch) as app:
        assert app.get("/device/v1/session", headers=old_header).status_code == 200
        assert app.get("/device/v1/session", headers=revoked_header).status_code == 401
    with _client(original, monkeypatch, "declared") as app:
        assert app.get("/device/v1/session", headers=old_header).status_code == 503
        assert app.get("/device/v1/conversations", headers=old_header).status_code == 503

    original_bytes = original.read_bytes()
    assert restore_device_history(snapshot=original, destination=recovered, owner_id="alice") == 1
    assert original.read_bytes() == original_bytes
    assert not list(stage.glob(".history-recovery-*"))
    with sqlite3.connect(recovered) as conn:
        assert conn.execute("SELECT COUNT(*) FROM sessions").fetchone() == (0,)
        assert conn.execute("SELECT owner_id FROM device_conversations").fetchall() == [("alice",)]
    with _client(recovered, monkeypatch) as app:
        assert app.get("/device/v1/session", headers=old_header).status_code == 401
        assert app.get("/device/v1/session", headers=revoked_header).status_code == 401
        assert app.get("/device/v1/session", headers={"Authorization": "Bearer wrong"}).status_code == 401
        fresh = DeviceSessionStore(recovered).issue(owner_id="alice", device_id=alice_other, ttl_seconds=600)
        fresh_header = {"Authorization": "Bearer " + fresh.token}
        result = app.get("/device/v1/conversations/" + record.id, headers=fresh_header)
        assert [row["content"] for row in result.json()["messages"]] == ["local question", "local reply"]
        assert app.get("/device/v1/conversations/" + foreign_record.id, headers=fresh_header).status_code == 404
    with pytest.raises(FileExistsError):
        restore_device_history(snapshot=original, destination=recovered, owner_id="alice")


def test_corrupt_database_denies_runtime_and_never_promotes_a_restore(tmp_path, monkeypatch):
    stage = _private(tmp_path / "device")
    broken, recovered = stage / "broken.sqlite", stage / "fresh.sqlite"
    broken.write_bytes(b"malformed snapshot")
    broken.chmod(0o600)
    original_bytes = broken.read_bytes()
    with _client(broken, monkeypatch) as app:
        response = app.get("/device/v1/session", headers={"Authorization": "Bearer " + "x" * 43})
        assert response.status_code == 503
        assert str(broken) not in response.text
    with pytest.raises(DeviceSessionUnavailable):
        restore_device_history(snapshot=broken, destination=recovered, owner_id="alice")
    assert broken.read_bytes() == original_bytes and not recovered.exists()
