"""Owner-only bridge from a selected PNG to the existing, default-deny OCR Gateway."""
from __future__ import annotations

import base64
import binascii
from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from aura_core.mcp.gateway import MCPGateway
from aura_core.providers.tesseract_ocr_mcp import GovernedOCRReader, OCRDenied, OCRTurkishDataUnavailable, OCRUnavailable
from aura_core.security.http_auth import authenticated_principal

router = APIRouter(prefix="/api/vision/ocr", tags=["local-ocr"])


class SelectedPNG(BaseModel):
    model_config = ConfigDict(extra="forbid")
    image_base64: str = Field(min_length=20, max_length=((8 * 1024 * 1024 + 2) // 3) * 4)
    language: Literal["eng", "tur", "eng+tur"]
    confirmed: StrictBool
    include_regions: StrictBool = False


@router.post("")
async def read_selected_png(
    body: SelectedPNG, request: Request, response: Response,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    if principal_id != "local_owner" or not request.client or request.client.host not in {
        "127.0.0.1", "::1",
    }:
        raise HTTPException(403, "Local Owner required")
    if body.confirmed is not True:
        raise HTTPException(409, "Explicit selected-image consent is required")
    gateway = getattr(request.app.state, "mcp_gateway", None)
    if getattr(request.app.state, "ocr_provider_configured", False) is not True or not isinstance(gateway, MCPGateway):
        raise HTTPException(503, "Local Tesseract OCR is not configured")
    try:
        image = base64.b64decode(body.image_base64, validate=True)
        evidence = await GovernedOCRReader(gateway, authenticated_principal_id=principal_id).read(
            image, language=body.language, capture_confirmed=body.confirmed, include_regions=body.include_regions,
        )
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(422, "Invalid selected PNG") from exc
    except OCRDenied as exc:
        raise HTTPException(403, "Explicit OCR permission is required") from exc
    except OCRTurkishDataUnavailable as exc:
        raise HTTPException(503, "ocr_turkish_data_unavailable") from exc
    except OCRUnavailable as exc:
        raise HTTPException(503, "Local Tesseract OCR failed or could not read this PNG") from exc
    response.headers["Cache-Control"] = "no-store"
    result = asdict(evidence)
    if not body.include_regions:
        result.pop("regions")
    return {**result, "cloud_used": False}
