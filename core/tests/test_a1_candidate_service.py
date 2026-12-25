from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import textwrap

import pytest

CANDIDATE = Path(__file__).resolve().parents[1] / "deployment/a1-candidate"
MODULE = importlib.util.spec_from_file_location("a1_candidate_guard", CANDIDATE / "preflight.py")
assert MODULE is not None and MODULE.loader is not None
guard = importlib.util.module_from_spec(MODULE)
MODULE.loader.exec_module(guard)


@pytest.fixture()
def candidate(tmp_path):
    root = tmp_path / ".local/share/aura-a1-candidate"
    secrets = tmp_path / ".config/aura-a1-candidate/core.env"
    root.mkdir(mode=0o700, parents=True)
    (root / "state").mkdir(mode=0o700)
    (root / "models").mkdir(mode=0o700)
    secrets.parent.mkdir(mode=0o700, parents=True)
    tokens = {"AURA_API_BEARER_TOKEN": "A" * 43, "AURA_EVENT_STREAM_TOKEN": "B" * 43}
    secrets.write_text("".join(f"{key}={value}\n" for key, value in tokens.items()))
    secrets.chmod(0o600)
    env = {**guard.CORE_ENV, **tokens, "AURA_DATA_DIR": str(root / "state"),
           "AURA_MEMORY_DB": str(root / "state/episodic-memory.sqlite3")}
    return tmp_path, root, secrets, env


def test_units_define_no_activation_and_fit_isolated_resource_budget():
    core = (CANDIDATE / "aura-a1-core-candidate.service").read_text()
    ollama = (CANDIDATE / "aura-a1-ollama-candidate.service").read_text()
    assert "[Install]" not in core + ollama
    assert "CPUQuota=50%" in core and "CPUQuota=150%" in ollama
    assert "MemoryMax=3G" in core and "MemoryMax=7G" in ollama
    assert "127.0.0.1:11435" in core and "127.0.0.1:11435" in ollama
    assert "OLLAMA_NO_CLOUD=1" in ollama
    assert "UMask=0077" in core and "Restart=on-failure" in core + ollama


def test_preflight_guards_candidate_state_and_credential_file(candidate):
    home, root, secret_file, env = candidate
    guard.check(home, "core", env)
    guard.check(home, "ollama", {**guard.OLLAMA_ENV, "OLLAMA_MODELS": str(root / "models")})
    with pytest.raises(ValueError):
        guard.check(home, "core", {**env, "AURA_CORE_HOST": "0.0.0.0"})
    real_secret = secret_file.read_bytes()
    secret_file.write_bytes(real_secret + b"AURA_CORE_PORT=8000\n")
    with pytest.raises(ValueError):
        guard.check(home, "core", env)
    secret_file.write_bytes(real_secret)
    secret_file.chmod(0o640)
    with pytest.raises(ValueError):
        guard.check(home, "core", env)
    secret_file.chmod(0o600)
    db = root / "state/episodic-memory.sqlite3"
    db.symlink_to(secret_file)
    with pytest.raises(ValueError):
        guard.check(home, "core", env)


def test_separate_candidate_process_retains_owner_state_and_auth_after_restart(candidate):
    home, _, _, env = candidate
    script = textwrap.dedent(
        """
        import os, sys
        from fastapi import FastAPI, Depends
        from fastapi.testclient import TestClient
        from aura_core.application.episodic_memory import EpisodicMemoryStore
        from aura_core.security.http_auth import authenticated_principal, load_http_auth_config
        os.umask(0o077)
        store = EpisodicMemoryStore.from_environment()
        if sys.argv[1] == "seed":
            store.save_preference(principal_id="local_owner", topic="dil", value="Türkçe", expected_revision=0)
        else:
            assert store.get_topic_preference(principal_id="another_owner", topic="dil") is None
            app = FastAPI()
            app.state.http_bearer_token, app.state.http_principal_id = load_http_auth_config()
            @app.get("/witness")
            def witness(principal: str = Depends(authenticated_principal)):
                return {"value": store.get_topic_preference(principal_id=principal, topic="dil").value}
            test = TestClient(app)
            assert test.get("/witness").status_code == 401
            assert test.get("/witness", headers={"Authorization": "Bearer " + "X" * 43}).status_code == 401
            assert test.get("/witness", headers={"Authorization": "Bearer " + "A" * 43}).json() == {"value": "Türkçe"}
        """
    )
    for phase in ("seed", "fresh_process"):
        guard.check(home, "core", env)
        subprocess.run([sys.executable, "-c", script, phase],
                       env={**os.environ, **env}, check=True, timeout=15)
