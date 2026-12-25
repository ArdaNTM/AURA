from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient

from aura_core.application import developer_workbench as workbench
from aura_core.application.sandbox_runner import SandboxAuthorizationError, SandboxResult, SandboxUnavailable
from aura_core.config.backend import BackendConfig
from aura_core.config.kernel import KernelConfig
from aura_core.config.logging import LoggingConfig
from aura_core.config.runtime import RuntimeConfig
from aura_core.kernel.permissions import AuthorizationDecision, AuthorizationLevel, PermissionPolicy
from aura_core.kernel.runtime import AuraKernel
from aura_core.mcp.gateway import MCPGateway


def _app():
    app = FastAPI()
    app.include_router(workbench.router)
    app.state.http_bearer_token = "test-token"
    app.state.http_principal_id = "local_owner"
    return app


def _gateway(app):
    kernel = AuraKernel(KernelConfig(
        runtime=RuntimeConfig(model="Test", runtime="mock"), backend=BackendConfig(), logging=LoggingConfig(),
    ))
    kernel.bootstrap()
    kernel.start()
    workbench.register_workbench_syntax(kernel)
    app.state.mcp_gateway = MCPGateway(kernel.capability_registry, kernel.provider_registry,
                                      kernel.permission_engine, event_bus=kernel.event_bus)
    return kernel


def _allow(kernel):
    kernel.permission_engine.add_policy(PermissionPolicy(
        "owner.syntax", "1", "local_owner", "sandbox.python.syntax", "sandbox.python.syntax",
        "local-sandbox/syntax", AuthorizationLevel.EXECUTE, AuthorizationDecision.ALLOW,
    ))


TOKEN = {"Authorization": "Bearer test-token"}
BASE = "/api/developer/workbench"


def test_read_only_snapshot_graph_documentation_and_exact_repair_preview(tmp_path):
    path = tmp_path / "module.py"
    source = "from kit.helper import double\n\ndef total(items=[]):\n    return double(len(items))\n"
    path.write_text(source)
    raw = {"primary_module": "kit.main", "sources": {"kit.main": source, "kit.helper": "def double(x):\n    return x * 2\n"}}
    with TestClient(_app()) as client:
        assert client.post(BASE + "/inspect", json=raw).status_code == 401
        before = client.post(BASE + "/inspect", headers=TOKEN, json=raw)
        assert before.status_code == 200
        data = before.json()
        assert data["graph"]["local_edges"] == [["kit.main", "kit.helper"]]
        assert "total(items)" in data["documentation"]
        assert [x["category"] for x in data["findings"]] == ["mutable_default"]
        assert not data["code_executed"] and not data["github_changed"]
        patch = {"expected_sha256": "0" * 64, "old_text": "items=[]", "new_text": "items=()"}
        assert client.post(BASE + "/inspect", headers=TOKEN, json={**raw, "change": patch}).status_code == 422
        patch["expected_sha256"] = data["source_sha256"]
        after = client.post(BASE + "/inspect", headers=TOKEN, json={**raw, "change": patch})
        assert after.status_code == 200 and after.json()["findings"] == []
        assert "items=()" in after.json()["preview"]["source"]
        assert after.json()["source_sha256"] != data["source_sha256"]
        assert not after.json()["filesystem_changed"]
    assert path.read_text() == source


def test_probe_needs_explicit_consent_fresh_scope_and_bound_snapshot(monkeypatch, tmp_path):
    app = _app()
    calls = []
    kernel = _gateway(app)
    marker = tmp_path / "must-not-run"
    source = f"open({str(marker)!r}, 'w').write('not permitted to run')\n"
    data = {"source": source, "expected_sha256": hashlib.sha256(source.encode()).hexdigest(), "confirmed": True}

    class FixtureRunner:
        def __init__(self, *, policy, authorizer):
            self.policy = policy
            self.authorizer = authorizer

        def run(self, job):
            job.validate(self.policy)
            if not self.authorizer(job):
                raise SandboxAuthorizationError
            calls.append(job)
            assert job.source == workbench._COMPILE_PROBE
            assert json.loads(job.input_json)["source"] in {source, "return 1\n"}
            # Unit witness for the fixed probe only; never run caller code.
            env = {**os.environ, "AURA_JOB_INPUT_JSON": job.input_json}
            result = subprocess.run([sys.executable, "-I", "-S", "-c", job.source], env=env,
                                    capture_output=True, text=True, timeout=2, check=True)
            return SandboxResult(job.job_id, "completed", result.returncode, result.stdout, result.stderr, 0)

    monkeypatch.setattr(workbench, "DockerPythonRunner", FixtureRunner)
    with TestClient(app) as client:
        assert client.post(BASE + "/verify", headers=TOKEN, json={**data, "confirmed": False}).status_code == 409
        assert client.post(BASE + "/verify", headers=TOKEN, json={**data, "expected_sha256": "0" * 64}).status_code == 409
        assert not kernel.permission_engine.audit_records() and not calls
        denied = client.post(BASE + "/verify", headers=TOKEN, json=data)
        assert denied.status_code == 403 and not calls
        _allow(kernel)
        verified = client.post(BASE + "/verify", headers=TOKEN, json=data)
        assert verified.status_code == 200 and verified.json()["syntax"] is True
        assert verified.json()["source_executed"] is False
        assert verified.json()["tests_executed"] is False
        bad_code = "return 1\n"
        syntax = client.post(BASE + "/verify", headers=TOKEN, json={
            **data, "source": bad_code, "expected_sha256": hashlib.sha256(bad_code.encode()).hexdigest(),
        })
        assert syntax.status_code == 200 and syntax.json()["syntax"] is False and syntax.json()["line"] == 1
        permissions = [record.request for record in kernel.permission_engine.audit_records()]
        assert all(x.principal_id == "local_owner" and x.resource_scope == "local-sandbox/syntax" for x in permissions)
        assert len({x.task_id for x in permissions}) == 3
        kernel.permission_engine.revoke_policy("owner.syntax")
        assert client.post(BASE + "/verify", headers=TOKEN, json=data).status_code == 403
        assert len(calls) == 2
    kernel.stop()
    assert not marker.exists()


def test_unavailable_isolation_never_falls_back_to_host(monkeypatch):
    app = _app()
    kernel = _gateway(app)
    _allow(kernel)

    class MissingDocker:
        def __init__(self, **_kwargs):
            pass

        def run(self, _job):
            raise SandboxUnavailable("unconfigured test fixture")

    monkeypatch.setattr(workbench, "DockerPythonRunner", MissingDocker)
    source = "x = 1"
    with TestClient(app) as client:
        response = client.post(BASE + "/verify", headers=TOKEN, json={
            "source": source, "expected_sha256": hashlib.sha256(source.encode()).hexdigest(), "confirmed": True,
        })
        assert response.status_code == 503
        assert "fixture" not in response.text
    kernel.stop()


def test_direct_syntax_provider_is_inert_without_gateway_dispatch():
    import asyncio

    try:
        asyncio.run(workbench.WorkbenchSyntaxMCP().call_tool("check_python_syntax", {"source": "x = 1"}))
    except PermissionError:
        pass
    else:
        raise AssertionError("Provider called without scoped dispatch")
