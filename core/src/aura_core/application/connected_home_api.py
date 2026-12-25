"""Owner-only, read-only view over an already provisioned home MCP provider."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from aura_core.application.governed_ha_state import GovernedHomeAssistantStateReader, HomeStateDenied
from aura_core.application.governed_home_inventory import (
    GovernedHomeInventoryReader, HomeInventoryDenied, HomeInventoryInvalid,
)
from aura_core.mcp.gateway import MCPGateway
from aura_core.security.http_auth import authenticated_principal
from aura_core.security.local_only import require_local_http_request

router = APIRouter(prefix="/api/runtime/connected-home")


def _gateway(request: Request, principal_id: str) -> MCPGateway:
    require_local_http_request(request)
    if principal_id != "local_owner":
        raise HTTPException(403, "Local Owner required")
    gateway = getattr(request.app.state, "mcp_gateway", None)
    if not isinstance(gateway, MCPGateway):
        raise HTTPException(503, "Home provider unavailable")
    return gateway


async def _discover(gateway: MCPGateway, principal_id: str):
    try:
        return await GovernedHomeInventoryReader(gateway, authenticated_principal_id=principal_id).discover()
    except HomeInventoryDenied as exc:
        raise HTTPException(403, "Home inventory is not enabled or authorized") from exc
    except HomeInventoryInvalid as exc:
        raise HTTPException(503, "Home inventory unavailable") from exc


@router.get("")
async def home_inventory(request: Request, response: Response,
                         principal_id: str = Depends(authenticated_principal)):
    gateway = _gateway(request, principal_id)
    inventory = await _discover(gateway, principal_id)
    response.headers["Cache-Control"] = "private, no-store"
    return {"read_only": True, "devices": [asdict(device) for device in inventory.devices]}


@router.get("/{device_id}/state")
async def home_state(device_id: str, request: Request, response: Response,
                     principal_id: str = Depends(authenticated_principal)):
    gateway = _gateway(request, principal_id)
    # Re-read trusted provider inventory at the moment of request; never
    # accept the browser's copy or widen a state permission into a command.
    inventory = await _discover(gateway, principal_id)
    try:
        result = await GovernedHomeAssistantStateReader(
            gateway, authenticated_principal_id=principal_id, authorized_inventory=inventory,
        ).read(device_id=device_id)
    except HomeStateDenied as exc:
        raise HTTPException(403, "Entity unavailable or not authorized") from exc
    except ValueError as exc:
        raise HTTPException(503, "Entity state unavailable") from exc
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(result.sampled_at)).total_seconds()
    if not -2 <= age <= 30 or result.state in {"unavailable", "unknown"}:
        raise HTTPException(409, "No current usable entity state")
    response.headers["Cache-Control"] = "private, no-store"
    return asdict(result)
