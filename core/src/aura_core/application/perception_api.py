"""Compatibility entry points cannot bypass the governed HUD."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from aura_core.application.hud_api import ScreenReadRequest, read_screen
from aura_core.security.http_auth import authenticated_principal
from aura_core.security.local_only import require_local_http_request

router = APIRouter(prefix="/api/perception", tags=["controlled-perception"])


class VisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    principal_id: str = Field(min_length=1, max_length=128)
    prompt: str = Field(default="Describe the visible screen.", min_length=1, max_length=400)
    confirmed: bool = False


@router.post("/screen/describe")
async def describe_screen(body: VisionRequest, request: Request,
                          principal: str = Depends(authenticated_principal)) -> dict[str, object]:
    require_local_http_request(request)
    if body.principal_id != principal:
        raise HTTPException(403, "Authenticated principal mismatch")
    # Same native Owner consent, approval fingerprint and single-use Gateway
    # consumption as the HUD. A body flag alone cannot trigger capture.
    return await read_screen(ScreenReadRequest(prompt=body.prompt, confirmed=body.confirmed),
                             request, principal_id=principal)


@router.post("/proactive/notify")
async def proactive_notify(request: Request, principal: str = Depends(authenticated_principal)) -> None:
    require_local_http_request(request)
    raise HTTPException(410, "Direct notification delivery was retired; use authorized event delivery.")
