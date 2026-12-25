from asyncio import Event

from fastapi import FastAPI
from fastapi.testclient import TestClient

from aura_core.application.autonomy_api import router
from aura_core.application.task_state_machine import TaskState, TaskStateMachine
from aura_core.application.tasks import AgentTaskService


def test_local_owner_can_hold_only_tasks_in_their_governed_run(tmp_path):
    class NoDispatch:
        async def execute(self, *_args, **_kwargs):
            raise AssertionError("Control operation must not invoke a runtime")

    ledger = TaskStateMachine(tmp_path / "long-task.sqlite")
    try:
        owned = ledger.create_task(principal_id="owner", goal="private objective")
        unrelated = ledger.create_task(principal_id="owner", goal="outside current run")
        app = FastAPI()
        app.include_router(router)
        app.state.http_bearer_token = "test-token"
        app.state.http_principal_id = "owner"
        app.state.task_service = AgentTaskService(NoDispatch(), state_machine=ledger)
        app.state.autonomy_runs = {
            "test": {"principal_id": "owner", "stage_ids": (owned.task_id,),
                     "state": "running", "cancel_event": Event()},
            "foreign": {"principal_id": "someone else", "stage_ids": ()},
        }
        headers = {"Authorization": "Bearer test-token"}

        with TestClient(app) as client:
            base = "/api/autonomy/runs/test"
            hold = f"{base}/tasks/{owned.task_id}/hold"
            assert client.get(base + "/progress").status_code == 401
            assert client.get("/api/autonomy/runs/foreign/progress", headers=headers).status_code == 404
            assert client.put(f"{base}/tasks/{unrelated.task_id}/hold", headers=headers,
                              json={"hold": True, "revision": 0}).status_code == 404
            listing = client.get(base + "/progress", headers=headers).json()
            assert [item["task_id"] for item in listing["tasks"]] == [owned.task_id]
            assert "goal" not in listing["tasks"][0]
            assert client.put(hold, headers=headers, json={"hold": True, "revision": True}).status_code == 422
            held = client.put(hold, headers=headers, json={"hold": True, "revision": 0})
            assert held.status_code == 200 and held.json()["state"] == "paused"
            assert client.put(hold, headers=headers, json={"hold": False, "revision": 0}).status_code == 409
            released = client.put(hold, headers=headers, json={"hold": False, "revision": held.json()["revision"]})
            assert released.status_code == 200 and released.json()["state"] == "ready"
        assert ledger.get(owned.task_id, principal_id="owner").state is TaskState.READY
    finally:
        ledger.close()


def test_registered_goal_can_pause_but_resume_does_not_reuse_gateway_permission(tmp_path):
    import asyncio
    from types import SimpleNamespace

    import httpx

    from aura_core.agent.runtime import AgentExecutor
    from aura_core.application.autonomy_composition import ExecutionResultVerifier
    from aura_core.application.autonomous_adapters import (
        AllowedOperation, BudgetAutonomyGovernor, CapabilityDrivenPlanner, DockerIsolatedSandbox,
    )
    from aura_core.application.governed_autonomous_loop import GovernedAutonomousLoop
    from aura_core.application.specialist_selection import SpecialistProfile
    from aura_core.kernel.capabilities import CapabilityCategory, CapabilityDefinition, CapabilityRegistry, ProviderType
    from aura_core.kernel.events import EventBus
    from aura_core.kernel.permissions import AuthorizationDecision, AuthorizationLevel, PermissionEngine, PermissionPolicy, RiskLevel
    from aura_core.kernel.services import ServiceCategory, ServiceDefinition, ServiceRegistry
    from aura_core.mcp.gateway import MCPGateway
    from aura_core.mcp.mcp_provider import MCPProvider
    from aura_core.mcp.provider import ProviderDefinition, ProviderRegistry

    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        calls = []

        class EchoConnection:
            is_connected = True

            async def list_tools(self):
                return SimpleNamespace(tools=[SimpleNamespace(
                    name="echo", description="Echo fixture",
                    inputSchema={"type": "object", "properties": {"message": {"type": "string"}}},
                )])

            async def call_tool(self, name, arguments):
                calls.append(arguments["message"])
                if arguments["message"] == "first":
                    started.set()
                    await release.wait()
                return {"echo": arguments["message"]}

        class TwoStepProposal:
            async def complete_json(self, **_kwargs):
                return {"steps": [
                    {"capability_id": "test.echo", "operation_id": "test.echo", "tool_name": "echo",
                     "arguments": {"message": "first"}, "depends_on": []},
                    {"capability_id": "test.echo", "operation_id": "test.echo", "tool_name": "echo",
                     "arguments": {"message": "second"}, "depends_on": ["step-1"]},
                ]}

        bus, services = EventBus(), ServiceRegistry()
        svc = services.register(ServiceDefinition("echo-fixture", "1", "aura", ServiceCategory.MCP), object())
        providers, capabilities = ProviderRegistry(services, bus), CapabilityRegistry(services, bus)
        providers.register(ProviderDefinition("echo:local", "echo", "1", svc.service_id), MCPProvider(EchoConnection()))
        capabilities.register(CapabilityDefinition(
            "test.echo", "Echo", "1", "Synthetic echo only", "echo:local",
            ProviderType.MCP, CapabilityCategory.AUTOMATION, tool_name="echo"))
        engine = PermissionEngine(capabilities, bus)
        engine.add_policy(PermissionPolicy("allow-echo", "1", "local_owner", "test.echo", "test.echo",
                                           "local_default", AuthorizationLevel.EXECUTE, AuthorizationDecision.ALLOW))
        ledger = TaskStateMachine(tmp_path / "governed.sqlite")
        task_service = AgentTaskService(AgentExecutor(MCPGateway(capabilities, providers, engine), bus),
                                        state_machine=ledger)
        app = FastAPI()
        app.include_router(router)
        app.state.http_bearer_token, app.state.http_principal_id = "test-token", "local_owner"
        app.state.task_service = task_service
        app.state.governed_autonomous_loop = GovernedAutonomousLoop(
            planner=CapabilityDrivenPlanner(completion_provider=TwoStepProposal(), operations=[
                AllowedOperation("test.echo", "test.echo", "echo", RiskLevel.LOW,
                                 frozenset({"message"}), specialist_role="researcher")],
                capability_registry=capabilities, specialist_profiles=(
                    SpecialistProfile("echo-research-fixture", "researcher", "test.echo", "echo:local"),)),
            sandbox=DockerIsolatedSandbox(), verifier=ExecutionResultVerifier(),
            governor=BudgetAutonomyGovernor(allowed_principals=frozenset({"local_owner"})),
            task_service=task_service, max_iterations=1, overall_timeout_seconds=6,
        )
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost",
                                         headers={"Authorization": "Bearer test-token"}) as client:
                created = await client.post("/api/autonomy/runs", json={"goal": "two local echoes",
                    "principal_id": "local_owner", "resource_scope": "local_default", "confirmed": True})
                assert created.status_code == 202
                run_id = created.json()["run_id"]
                base = f"/api/autonomy/runs/{run_id}"
                await asyncio.wait_for(started.wait(), 2)
                first, second = (await client.get(base + "/progress")).json()["tasks"]
                assert first["state"] == "running" and second["state"] == "pending"
                assert second["dependencies"] == [first["task_id"]]
                assert first["planned_specialist_role"] == second["planned_specialist_role"] == "researcher"
                control = f'{base}/tasks/{second["task_id"]}/hold'
                held = await client.put(control, json={"hold": True, "revision": second["revision"]})
                assert held.status_code == 200 and held.json()["state"] == "paused"
                release.set()
                async def wait_for_first():
                    while ledger.get(first["task_id"], principal_id="local_owner").state is not TaskState.SUCCEEDED:
                        await asyncio.sleep(0.005)
                await asyncio.wait_for(wait_for_first(), 2)
                assert calls == ["first"]
                engine.revoke_policy("allow-echo")
                resumed = await client.put(control, json={"hold": False, "revision": held.json()["revision"]})
                assert resumed.status_code == 200
                await asyncio.wait_for(app.state.autonomy_runs[run_id]["task"], 2)
                assert (await client.get(base)).json()["state"] == "needs_review"
                assert ledger.get(second["task_id"], principal_id="local_owner").state is TaskState.FAILED
                assert calls == ["first"]
        finally:
            release.set()
            for item in getattr(app.state, "autonomy_runs", {}).values():
                item["task"].cancel()
                await asyncio.gather(item["task"], return_exceptions=True)
            ledger.close()

    asyncio.run(scenario())
