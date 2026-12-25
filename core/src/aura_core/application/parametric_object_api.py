"""Small Turkish vocabulary for editable, visual box/cylinder prototypes."""
from __future__ import annotations

import math
import re
from dataclasses import asdict
from decimal import Decimal
from typing import Annotated, Literal
from unicodedata import normalize

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from aura_core.application.parametric_mesh import make_box, make_cylinder
from aura_core.application.physics_simulation import simulate_mass_spring_damper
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

_EDITS = {
    "genişliğini": "width_mm", "derinliğini": "depth_mm",
    "yüksekliğini": "height_mm", "yarıçapını": "radius_mm",
}
_EDIT = re.compile(
    r"(" + "|".join(_EDITS) + r")\s+(?:" + _MEASUREMENT + r"\s+)?(artır|arttır|azalt|yap)"
)
_DIM_LABELS = {"width_mm": "Genişliği", "depth_mm": "Derinliği", "height_mm": "Yüksekliği", "radius_mm": "Yarıçapı"}


class ParameterCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str = Field(min_length=1, max_length=400)


class PrototypeParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shape: Literal["kutu", "silindir"]
    parameters_mm: dict[str, Annotated[float, Field(strict=True, ge=0.1, le=500)]] = Field(min_length=2, max_length=3)
    material: Literal["ahşap", "plastik", "metal", "mat"]


class ParameterRevision(PrototypeParameters):
    command: str = Field(min_length=1, max_length=160)


class SpringModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mass_kg: float = Field(strict=True, ge=0.01, le=50)
    stiffness_n_per_m: float = Field(strict=True, ge=0, le=500)
    damping_n_s_per_m: float = Field(strict=True, ge=0, le=75)
    displacement_mm: float = Field(strict=True, ge=-100, le=100)


class PrototypeReportRequest(PrototypeParameters):
    spring: SpringModel


def _phrase(command: str, limit: int) -> str:
    if type(command) is not str or len(command) > limit or any(not c.isprintable() for c in command):
        raise ValueError("Invalid prototype command")
    return normalize("NFC", command).replace("I", "ı").replace("İ", "i").lower().strip()


def _mesh(shape: str, dims: dict[str, float], material: str):
    expected = {"width_mm", "depth_mm", "height_mm"} if shape == "kutu" else {"radius_mm", "height_mm"}
    if set(dims) != expected or material not in _MATERIALS:
        raise ValueError("Missing or incompatible prototype parameters")
    return make_box(**dims) if shape == "kutu" else make_cylinder(**dims)


def _model(shape: str, dims: dict[str, float], material: str) -> dict:
    mesh = _mesh(shape, dims, material)
    return {
        "shape": shape, "parameters_mm": dims, "material": material, "display_color": _MATERIALS[material],
        "vertices_mm": mesh.vertices_mm, "triangles": mesh.triangles,
        "physically_validated": False, "manufacturing_approved": False,
    }


def create_prototype_object(command: str) -> dict:
    phrase = _phrase(command, 400)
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

    if material is None:
        raise ValueError("Missing prototype material")
    return _model(shape, {key: float(value) for key, value in parameters.items()}, material)


def revise_prototype(body: ParameterRevision) -> dict:
    change = _EDIT.fullmatch(_phrase(body.command, 160).rstrip("."))
    expected = {"width_mm", "depth_mm", "height_mm"} if body.shape == "kutu" else {"radius_mm", "height_mm"}
    if not change or set(body.parameters_mm) != expected:
        raise ValueError("Invalid shape-specific dimension edit")
    term, amount, unit, action = change.groups()
    field = _EDITS[term]
    if field not in body.parameters_mm:
        raise ValueError("This parameter does not belong to the selected shape")
    current = Decimal(str(body.parameters_mm[field]))
    if amount is None:
        verb = "artırayım" if action in {"artır", "arttır"} else "azaltayım" if action == "azalt" else "ayarlayayım"
        return {"status": "needs_amount", "message": f"{_DIM_LABELS[field]} kaç mm veya cm {verb}?",
                "field": field, "current_mm": float(current)}
    measure = Decimal(amount.replace(",", ".")) * (10 if unit == "cm" else 1)
    if measure <= 0:
        raise ValueError("Edit amount must be positive")
    revised = measure if action == "yap" else current + (measure if action in {"artır", "arttır"} else -measure)
    if not Decimal("0.1") <= revised <= 500:
        raise ValueError("Edited dimension outside 0.1..500 mm")
    model = _model(body.shape, {**body.parameters_mm, field: float(revised)}, body.material)
    return {"status": "updated", "field": field, "before_mm": float(current),
            "after_mm": float(revised), "model": model}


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


@router.post("/revise")
async def revise_selected_prototype(body: ParameterRevision, request: Request, response: Response,
                                    principal_id: str = Depends(authenticated_principal)):
    require_local_http_request(request)
    if principal_id != "local_owner":
        raise HTTPException(403, "Local Owner required")
    try:
        result = revise_prototype(body)
    except ValueError as exc:
        raise HTTPException(422, "Specify a dimension of the selected shape and an in-range amount") from exc
    response.headers["Cache-Control"] = "private, no-store"
    return result


def _technical_report(body: PrototypeReportRequest) -> dict:
    mesh = _mesh(body.shape, body.parameters_mm, body.material)
    dims = body.parameters_mm
    volume = math.prod(dims.values()) if body.shape == "kutu" else math.pi * dims["radius_mm"] ** 2 * dims["height_mm"]
    inputs = body.spring
    # Fixed duration and small step; input bounds satisfy the integrator's
    # stability constraints. The material swatch has no relationship to mass,
    # stiffness, damping or any load-bearing property.
    sim = simulate_mass_spring_damper(
        mass_kg=inputs.mass_kg, spring_n_per_m=inputs.stiffness_n_per_m,
        damping_n_s_per_m=inputs.damping_n_s_per_m, initial_displacement_m=inputs.displacement_mm / 1000,
        initial_velocity_m_s=0, time_step_seconds=0.00005, steps=20_000, output_stride=2000,
    )
    return {
        "geometry": {"method": "parametric_mesh", "shape": body.shape, "parameters_mm": dims,
                     "material_visual_only": body.material, "analytic_volume_mm3": volume,
                     "mesh_volume_mm3": mesh.approximate_volume_mm3, "triangles": len(mesh.triangles)},
        "simulation": {"origin": "computed_numeric_no_model", "model": sim.model, "integrator": sim.integrator,
                       "time_step_seconds": sim.time_step_seconds, "steps": sim.steps,
                       "inputs": inputs.model_dump(), "samples": [asdict(sample) for sample in sim.samples],
                       "hardware_verified": sim.hardware_verified,
                       "numerical_convergence_verified": sim.numerical_convergence_verified},
        "physical_validation": False, "language_model_used": False,
    }


@router.post("/report")
async def report_selected_prototype(body: PrototypeReportRequest, request: Request, response: Response,
                                    principal_id: str = Depends(authenticated_principal)):
    require_local_http_request(request)
    if principal_id != "local_owner":
        raise HTTPException(403, "Local Owner required")
    try:
        # Keep numeric integration off the async request loop.
        from starlette.concurrency import run_in_threadpool
        result = await run_in_threadpool(_technical_report, body)
    except ValueError as exc:
        raise HTTPException(422, "Invalid bounds for this geometric model or simulation") from exc
    response.headers["Cache-Control"] = "private, no-store"
    return result
