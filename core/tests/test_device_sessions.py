from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from aura_core.application.device_session_api import configure_device_sessions
from aura_core.security.device_sessions import DeviceSessionStore, DeviceSessionUnavailable, initialize_device_store


@pytest.fixture
def state(tmp_path: Path):
    root = tmp_path / "device-sessions"
    root.mkdir(mode=0o700)
    path = root / "sessions.sqlite3"
    initialize_device_store(path)
    return path


def test_separate_credentials_revocation_rotation_and_expiry_persist(state):
    clock = [1000]
    store = DeviceSessionStore(state, clock=lambda: clock[0])
    pad, phone = str(uuid4()), str(uuid4())
    first = store.issue(owner_id="owner", device_id=pad, ttl_seconds=60)
    other = store.issue(owner_id="owner", device_id=phone, ttl_seconds=120)
    assert first.token != other.token and first.session.id != other.session.id
    assert store.verify(first.token) == first.session
    assert not store.revoke(owner_id="foreign", device_id=phone)
    assert store.revoke(owner_id="owner", device_id=pad)
    restarted = DeviceSessionStore(state, clock=lambda: clock[0])
    assert restarted.verify(first.token) is None
    assert restarted.verify(other.token) == other.session
    replacement = restarted.issue(owner_id="owner", device_id=phone, ttl_seconds=60)
    assert restarted.verify(other.token) is None
    assert restarted.verify(replacement.token) == replacement.session
    clock[0] = 1060
    assert restarted.verify(replacement.token) is None
    clock[0] = 1001
    assert DeviceSessionStore(state, clock=lambda: clock[0]).verify(replacement.token) is None
    with sqlite3.connect(state) as connection:
        assert all(isinstance(digest, bytes) and len(digest) == 32
                   for digest, in connection.execute("SELECT digest FROM sessions"))
    assert first.token.encode("ascii") not in state.read_bytes()


def test_runtime_cannot_provision_missing_or_insecure_db(state):
    missing = state.with_name("missing.sqlite3")
    with pytest.raises(DeviceSessionUnavailable):
        DeviceSessionStore(missing).verify("a" * 43)
    assert not missing.exists()
    state.chmod(0o644)
    with pytest.raises(DeviceSessionUnavailable):
        DeviceSessionStore(state).verify("a" * 43)


def test_device_route_has_no_management_surface_and_does_not_accept_core_bearer(state):
    app = FastAPI()
    store = DeviceSessionStore(state)
    paired = store.issue(owner_id="owner", device_id=str(uuid4()), ttl_seconds=60)
    configure_device_sessions(app, str(state))
    client = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 12500))
    assert {path for path in app.openapi()["paths"] if path.startswith("/device/")} == {"/device/v1/session", "/device/v1/conversations", "/device/v1/conversations/{conversation_id}"}
    assert client.get("/device/v1/session").status_code == 401
    assert client.get("/device/v1/session", headers={"Authorization": "Bearer " + "x" * 43}).status_code == 401
    headers = {"Authorization": "Bearer " + paired.token}
    good = client.get("/device/v1/session", headers=headers)
    assert good.json() == {"active": True, "expires_at": paired.session.expires_at}
    assert good.headers["Cache-Control"] == "no-store"
    assert client.get("/device/v1/session", headers={**headers, "Origin": "https://foreign.invalid"}).status_code == 403
    assert client.post("/device/v1/manage", headers=headers).status_code == 404
    assert store.revoke(owner_id="owner", device_id=paired.session.device_id)
    assert client.get("/device/v1/session", headers=headers).status_code == 401
