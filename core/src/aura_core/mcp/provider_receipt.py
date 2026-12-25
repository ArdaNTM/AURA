"""Typed evidence emitted only by a trusted in-process provider adapter.

An adapter may construct an acknowledgement only after validating the external
provider's genuine response and matching it to the just-dispatched operation.
It must not wrap client fields, remote MCP JSON, or model-generated text.
Acknowledgement is not proof of delivery or of the eventual external effect.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")


@dataclass(frozen=True, slots=True)
class AcknowledgedProviderCall:
    result: Any
    provider_reference: str
    operation_id: str


@dataclass(frozen=True, slots=True)
class BoundProviderReceipt:
    principal_id: str
    task_id: str
    step_id: str
    operation_id: str
    resource_scope: str
    provider_id: str
    provider_reference: str
    request_id: str

    def owner_view(self) -> dict[str, str]:
        # Only the current owner-scoped task response may expose this view.
        return {
            "status": "provider_acknowledged",
            "step_id": self.step_id,
            "operation_id": self.operation_id,
            "provider_id": self.provider_id,
            "provider_reference": self.provider_reference,
        }


def valid_reference(value: object) -> bool:
    return type(value) is str and _REF.fullmatch(value) is not None


def bind_provider_response(request, response, *, step_id: str) -> tuple[Any, BoundProviderReceipt | None]:
    """Bind the immediately returned registered Gateway result to server context."""
    from aura_core.kernel.permissions import AuthorizationDecision
    from aura_core.mcp.gateway import MCPGatewayRequest, MCPGatewayResponse

    output = response.result
    if type(output) is not AcknowledgedProviderCall:
        return output, None
    result = output.result
    if (type(request) is not MCPGatewayRequest or type(response) is not MCPGatewayResponse
            or response.decision is not AuthorizationDecision.ALLOW or not response.provider_id
            or response.tool_name != request.tool_name or not request.task_id or not step_id
            or output.operation_id != request.operation_id or not valid_reference(output.provider_reference)
            or not isinstance(result, dict) or result.get("status") == "failed"
            or result.get("isError") is True or result.get("is_error") is True):
        return result, None
    return result, BoundProviderReceipt(
        principal_id=request.principal_id, task_id=request.task_id, step_id=step_id,
        operation_id=request.operation_id, resource_scope=request.resource_scope,
        provider_id=response.provider_id, provider_reference=output.provider_reference,
        request_id=request.request_id,
    )
