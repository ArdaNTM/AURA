"""Small Turkish vocabulary for editable, visual box/cylinder prototypes."""
from __future__ import annotations

import re
from decimal import Decimal
from unicodedata import normalize

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from aura_core.application.parametric_mesh import make_box, make_cylinder
from aura_core.security.http_auth import authenticated_principal
from aura_core.security.local_only import require_local_http_request

router = APIRouter(prefix="/api/runtime/prototype-object")
_MATERIALS = {"ahşap": "#b78859", "plastik": "#54dab7", "metal": "#a5b8d0", "mat": "#79a9e3"}
_DIMENSIONS = {
    "genişlik": "width_mm", "genişliği": "width_mm", "derinlik": "depth_mm", "derinliği": "depth_mm",
    "yükseklik": "height_mm", "yüksekliği": "height_mm", "yarıçap": "radius_mm", "yarıçapı": "radius_mm",
}
_MEASUREMENT = r"([0-9]{1,3}(?:[.,][0-9]{1,3})?)\s*(mm|cm)\b"
_CLAUSE = re.compile(
    r"(?:(" + "|".join(sorted(_DIMENSIONS, key=len, reverse=True)) + r")\b\s*[:=]?\s*" + _MEASUREMENT
    + r"|malzeme\s*[:=]?\s*(ahşap|plastik|metal|mat)\b)"
)
_SEPARATOR = re.compile(r"(?:[\s;,]+(?:ve\s+)?)")
_HEAD = re.compile(r"(kutu|silindir)\s+")


class ParameterCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str = Field(min_length=1, max_length=400)


def create_prototype_object(command: str) -> dict:
    if type(command) is not str or len(command) > 400 or any(not c.isprintable() for c in command):
        raise ValueError("Invalid prototype command")
    phrase = normalize("NFC", command).replace("I", "ı").replace("İ", "i").lower().strip()
    phrase = re.sub(r"\s+(?:oluştur|üret|çiz)\.?$", "", phrase).rstrip(". ")
    head = _HEAD.match(phrase)
    if not head:
        raise ValueError("Supported shape is kutu or silindir")
    shape = head[1]
    parameters: dict[str, Decimal] = {}
    material = None
    cursor = head.end()
    while cursor < len(phrase):
        clause = _CLAUSE.match(phrase, cursor)
        if clause is None:
            raise ValueError("Unknown or ambiguous prototype parameter")
        dimension, number, unit, finish = clause.groups()
        if finish:
            if material is not None:
                raise ValueError("Duplicate material")
            material = finish
        else:
            field = _DIMENSIONS[dimension]
            if field in parameters:
                raise ValueError("Duplicate dimensions")
            mm = Decimal(number.replace(",", ".")) * (10 if unit == "cm" else 1)
            if not Decimal("0.1") <= mm <= 500:
                raise ValueError("Dimension outside 0.1..500 mm")
            parameters[field] = mm

        cursor = clause.end()
        if cursor == len(phrase):
            break
        separator = _SEPARATOR.match(phrase, cursor)
        if not separator or separator.end() == len(phrase):
            raise ValueError("Ambiguous prototype parameters")
        cursor = separator.end()

    expected = {"width_mm", "depth_mm", "height_mm"} if shape == "kutu" else {"radius_mm", "height_mm"}
    if set(parameters) != expected or material is None:
        raise ValueError("Missing or incompatible prototype parameters")
    dims = {key: float(value) for key, value in parameters.items()}
    mesh = make_box(**dims) if shape == "kutu" else make_cylinder(**dims)
    return {
        "shape": shape, "parameters_mm": dims, "material": material, "display_color": _MATERIALS[material],
        "vertices_mm": mesh.vertices_mm, "triangles": mesh.triangles,
        "physically_validated": False, "manufacturing_approved": False,
    }


@router.post("")
async def generate_prototype(body: ParameterCommand, request: Request, response: Response,
                             principal_id: str = Depends(authenticated_principal)):
    require_local_http_request(request)
    if principal_id != "local_owner":
        raise HTTPException(403, "Local Owner required")
    try:
        result = create_prototype_object(body.command)
    except ValueError as exc:
        raise HTTPException(422, "Specify one shape, its exact dimensions in mm or cm, and a material") from exc
    response.headers["Cache-Control"] = "private, no-store"
    return result
