"""Read-only Python workbench over explicit, user-supplied source snapshots."""
from __future__ import annotations

import hashlib
import json
import asyncio
from dataclasses import asdict
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from aura_core.application.code_insight import analyze_python_repository, inspect_python_source, render_python_api_markdown
from aura_core.application.offline_code_quality import review_static_python
from aura_core.application.sandbox_contract import SandboxJob, SandboxPolicy
from aura_core.application.sandbox_runner import DockerPythonRunner, SandboxUnavailable
from aura_core.application.text_change_preview import TextPatchRequest, preview_text_transaction
from aura_core.kernel.capabilities import CapabilityCategory, CapabilityDefinition, ProviderType
from aura_core.kernel.permissions import AuthorizationDecision, RiskLevel
from aura_core.kernel.services import ServiceCategory, ServiceDefinition
from aura_core.mcp.dispatch_context import current_dispatch
from aura_core.mcp.gateway import MCPGateway, MCPGatewayRequest
from aura_core.mcp.mcp_provider import MCPTool
from aura_core.mcp.provider import ProviderDefinition
from aura_core.security.http_auth import authenticated_principal

router = APIRouter(prefix="/api/developer/workbench", tags=["local developer workbench"])
_VERIFY_POLICY = SandboxPolicy(max_wall_time_seconds=6, max_output_bytes=2048)

# Submitted source is data, never the program being run. This fixed program only
# compiles to an in-memory code object; it never imports or evaluates that object.
_COMPILE_PROBE = """import json, os, sys
data = json.loads(os.environ["AURA_JOB_INPUT_JSON"])
try:
    compile(data["source"], "<reviewed-python>", "exec", dont_inherit=True)
except SyntaxError as exc:
    print(json.dumps({"syntax": False, "line": exc.lineno}))
    sys.exit(0)
else:
    print(json.dumps({"syntax": True, "line": None}))
"""


_SYNTAX_CAPABILITY = "sandbox.python.syntax"
_SYNTAX_TOOL = "check_python_syntax"
_SYNTAX_SCOPE = "local-sandbox/syntax"


class WorkbenchSyntaxMCP:
    provider_id = "aura.workbench-syntax"

    async def list_tools(self):
        return (MCPTool(_SYNTAX_TOOL, "Compile explicit Python source without executing it", {
            "type": "object", "properties": {"source": {"type": "string", "minLength": 1, "maxLength": 40000}},
            "required": ["source"], "additionalProperties": False,
        }),)

    async def call_tool(self, name, arguments=None):
        grant = current_dispatch()
        if (grant is None or grant.capability_id != _SYNTAX_CAPABILITY or grant.tool_name != _SYNTAX_TOOL
                or name != _SYNTAX_TOOL or grant.risk_level != "high"):
            raise PermissionError("Exact Gateway authorization is required")
        if type(arguments) is not dict or set(arguments) != {"source"} or type(arguments["source"]) is not str:
            raise ValueError("Invalid probe input")
        job = SandboxJob("syntax:" + uuid4().hex, grant.principal_id, "docker", _COMPILE_PROBE,
                         json.dumps(arguments, ensure_ascii=False, allow_nan=False), "governed-syntax-dispatch")

        def authorized(candidate: SandboxJob) -> bool:
            return candidate == job and current_dispatch() == grant

        runner = DockerPythonRunner(policy=_VERIFY_POLICY, authorizer=authorized)
        result = await asyncio.to_thread(runner.run, job)
        if result.job_id != job.job_id or result.status != "completed" or result.return_code != 0:
            raise SandboxUnavailable("Isolated syntax check did not complete")
        probe = json.loads(result.stdout)
        if type(probe) is not dict or set(probe) != {"syntax", "line"} or type(probe["syntax"]) is not bool:
            raise ValueError("Invalid probe output")
        if probe["line"] is not None and (probe["syntax"] or type(probe["line"]) is not int or probe["line"] < 1):
            raise ValueError("Invalid probe line")
        return probe


def register_workbench_syntax(kernel) -> None:
    service = kernel.service_registry.register(ServiceDefinition(
        "workbench-syntax", "1.0.0", "aura", ServiceCategory.MCP,
        capabilities=frozenset({_SYNTAX_CAPABILITY}),
    ), object())
    provider = WorkbenchSyntaxMCP()
    kernel.provider_registry.register(ProviderDefinition(
        provider.provider_id, "Fixed Python syntax probe", "1.0.0", service.service_id,
    ), provider)
    kernel.capability_registry.register(CapabilityDefinition(
        _SYNTAX_CAPABILITY, "Python syntax verification", "1.0.0",
        "Compile supplied source without executing it in isolated Docker",
        provider.provider_id, ProviderType.MCP, CapabilityCategory.CODING,
        tool_name=_SYNTAX_TOOL, risk_level="high",
    ))


class _StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class Change(_StrictBody):
    expected_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    old_text: str = Field(min_length=1, max_length=4096)
    new_text: str = Field(max_length=4096)


class InspectBody(_StrictBody):
    primary_module: str = Field(min_length=1, max_length=100)
    sources: dict[str, str] = Field(min_length=1, max_length=8)
    change: Change | None = None


class VerifyBody(_StrictBody):
    source: str = Field(min_length=1, max_length=40000)
    expected_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed: bool = False


def _local(request: Request) -> None:
    if request.client is None or request.client.host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(403, "Yalnız yerel bağlantıyla kullanılabilir.")


@router.post("/inspect")
def inspect_snapshot(body: InspectBody, request: Request,
                     principal: str = Depends(authenticated_principal)):
    _local(request)
    try:
        snapshot = dict(body.sources)
        if body.primary_module not in snapshot:
            raise ValueError("primary module not present")
        if any(len(value.encode("utf-8")) > 40000 for value in snapshot.values()):
            raise ValueError("module budget exceeded")
        if sum(len(value.encode("utf-8")) for value in snapshot.values()) > 120000:
            raise ValueError("snapshot budget exceeded")
        change_preview = None
        if body.change is not None:
            filename = body.primary_module.replace(".", "/") + ".py"
            change_preview = preview_text_transaction(
                {filename: snapshot[body.primary_module]},
                (TextPatchRequest(filename, body.change.expected_sha256, body.change.old_text,
                                  body.change.new_text),),
                principal_id=principal, task_id="review-" + uuid4().hex,
            )
            snapshot[body.primary_module] = change_preview.proposed_files[0][1]
        source = snapshot[body.primary_module]
        review = review_static_python(source)
        report = inspect_python_source(source, module_id=body.primary_module)
        graph = analyze_python_repository(snapshot)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(422, "Kaynak geçersiz, değişiklik eskimiş veya eşleşme birden fazla.") from exc
    return {
        "source_sha256": review.source_sha256,
        "findings": [asdict(item) for item in review.findings],
        "graph": asdict(graph),
        "documentation": render_python_api_markdown(report),
        "preview": None if change_preview is None else {
            "source": source, "original_sha256": change_preview.records[0].original_sha256,
        },
        "code_executed": False, "filesystem_changed": False, "github_changed": False,
    }


@router.post("/verify")
async def verify_snapshot(body: VerifyBody, request: Request,
                    principal: str = Depends(authenticated_principal)):
    _local(request)
    if not body.confirmed:
        raise HTTPException(409, "Sözdizimi denetimi için açık onay gerekiyor.")
    try:
        digest = hashlib.sha256(body.source.encode("utf-8")).hexdigest()
        payload = json.dumps({"source": body.source}, ensure_ascii=False, allow_nan=False)
        if len(payload.encode("utf-8")) > _VERIFY_POLICY.max_input_bytes:
            raise ValueError("source exceeds input budget")
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(422, "Kaynak doğrulama sınırını aşıyor.") from exc
    if digest != body.expected_sha256:
        raise HTTPException(409, "Kaynak önizlemeden sonra değişmiş.")
    gateway = getattr(request.app.state, "mcp_gateway", None)
    if not isinstance(gateway, MCPGateway):
        raise HTTPException(503, "İzinli doğrulama geçidi kullanılamıyor.")
    job_id = "workbench:" + uuid4().hex
    try:
        result = await gateway.invoke(MCPGatewayRequest(
            request_id="authorize:" + job_id, principal_id=principal,
            capability_id=_SYNTAX_CAPABILITY, operation_id=_SYNTAX_CAPABILITY, resource_scope=_SYNTAX_SCOPE,
            risk_level=RiskLevel.HIGH, tool_name=_SYNTAX_TOOL, task_id=job_id, arguments={"source": body.source},
        ))
    except Exception as exc:
        raise HTTPException(503, "Yalıtılmış sözdizimi denetimi tamamlanmadı.") from exc
    if result.decision is not AuthorizationDecision.ALLOW:
        raise HTTPException(403, "Mevcut yalıtılmış sözdizimi izni gerekli.")
    probe = result.result
    if (result.provider_id != WorkbenchSyntaxMCP.provider_id or type(probe) is not dict
            or set(probe) != {"syntax", "line"} or type(probe["syntax"]) is not bool):
        raise HTTPException(503, "Sözdizimi sonucu doğrulanamadı.")
    return {"source_sha256": digest, "syntax": probe["syntax"], "line": probe["line"],
            "source_executed": False, "tests_executed": False, "filesystem_changed": False,
            "github_changed": False, "isolation": "docker_no_network_no_host_mounts"}
