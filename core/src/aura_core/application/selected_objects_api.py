"""Owner-reviewed selected-frame analysis through the existing vision Gateway."""
from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from aura_core.application.local_object_detection import (
    GovernedLocalObjectDetector, ObjectDetectionUnavailable, SELECTED_FRAME_LABELS,
)
from aura_core.mcp.gateway import MCPGateway
from aura_core.providers.ocr_png_gate import normalize_ocr_png
from aura_core.providers.ollama_vision_mcp import (
    GovernedImageUnderstanding, ImageUnderstandingDenied, ImageUnderstandingUnavailable,
)
from aura_core.security.http_auth import authenticated_principal

router = APIRouter(prefix="/api/vision/selected-objects")


class SelectedObjectFrame(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_base64: str = Field(min_length=20, max_length=((8 * 1024 * 1024 + 2) // 3) * 4)
    confirmed: StrictBool


@router.post("")
async def selected_objects(
    body: SelectedObjectFrame, request: Request, response: Response,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    if principal_id != "local_owner" or not request.client or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "Local Owner required")
    if body.confirmed is not True:
        raise HTTPException(409, "Explicit selected-image consent is required")
    gateway = getattr(request.app.state, "mcp_gateway", None)
    if getattr(request.app.state, "selected_vision_configured", False) is not True or not isinstance(gateway, MCPGateway):
        raise HTTPException(503, "Selected-frame local vision is not configured")
    try:
        # Strip container metadata and validate geometry before decoding in the model.
        image = normalize_ocr_png(base64.b64decode(body.image_base64, validate=True))
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(422, "Invalid selected PNG") from exc
    detector = GovernedLocalObjectDetector(GovernedImageUnderstanding(gateway, authenticated_principal_id=principal_id))
    try:
        evidence = await detector.detect(image, capture_confirmed=True, selected_frame=True)
    except ImageUnderstandingDenied as exc:
        raise HTTPException(403, "Explicit vision permission is required") from exc
    except (ImageUnderstandingUnavailable, ObjectDetectionUnavailable) as exc:
        raise HTTPException(503, "Local model could not reliably describe the selected image") from exc
    response.headers["Cache-Control"] = "no-store"
    return {
        "objects": [
            {"label": SELECTED_FRAME_LABELS[item.label], "certainty": "unverified"}
            for item in evidence.objects
        ],
        "limited_categories": True, "cloud_used": False, "safe_for_automated_input": False,
    }
