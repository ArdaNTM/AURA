"""Owner-defined repeatable workflows over an isolated, pure skill catalog.

Definitions hold only step types, labels and input names. Actual run inputs and
outputs are not stored. No model, imported code, tool or external authority is
used. Other authorized workflows keep their existing Gateway boundaries.
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from aura_core.application.directive_decimal import verify_calculation
from aura_core.application.goal_planning import GoalStep, plan_goal_steps
from aura_core.enterprise.workflow_store import SQLiteWorkflowStore, WorkflowConflict, WorkflowStatus
from aura_core.security.http_auth import authenticated_principal

router = APIRouter(prefix="/api/workflows/local", tags=["owner workflow recipes"])
_Key = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,40}$")]


class _Closed(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class RecipeStep(_Closed):
    key: _Key
    label: str = Field(min_length=1, max_length=120)
    skill: Literal["decimal", "text-draft"]
    input_key: _Key
    depends_on: list[_Key] = Field(default_factory=list, max_length=8)


class RecipeDefinition(_Closed):
    title: str = Field(min_length=1, max_length=100)
    steps: list[RecipeStep] = Field(min_length=1, max_length=8)


class RunBody(_Closed):
    inputs: dict[_Key, str] = Field(min_length=1, max_length=8)
    confirmed: bool = False


def _store(request: Request) -> SQLiteWorkflowStore:
    if request.client is None or request.client.host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(403, "Yalnız yerel bağlantıyla kullanılabilir.")
    store = getattr(request.app.state, "workflow_store", None)
    if not isinstance(store, SQLiteWorkflowStore):
        raise HTTPException(503, "Yerel iş akışı deposu kullanılamıyor.")
    return store


def _public(recipe_id: str, value: RecipeDefinition) -> dict:
    return {"recipe_id": recipe_id, **value.model_dump()}


def _plan(definition: RecipeDefinition, *, principal: str, recipe_id: str):
    if not definition.title.strip() or any(ord(ch) < 32 or ord(ch) == 127 for ch in definition.title):
        raise ValueError("invalid title")
    steps = tuple(GoalStep(step.key, step.label, tuple(step.depends_on)) for step in definition.steps)
    return plan_goal_steps(steps, principal_id=principal, goal_id=recipe_id)


@router.post("/recipes", status_code=201)
def create_recipe(body: RecipeDefinition, request: Request,
                  principal: str = Depends(authenticated_principal)):
    store = _store(request)
    recipe_id = str(uuid4())
    try:
        projection = _plan(body, principal=principal, recipe_id=recipe_id)
        store.save_recipe(principal_id=principal, recipe_id=recipe_id, definition_json=body.model_dump_json())
    except ValueError as exc:
        raise HTTPException(422, "Adım listesi veya bağımlılıkları geçersiz.") from exc
    except WorkflowConflict as exc:
        raise HTTPException(409, "Yerel tarif sınırı doldu.") from exc
    return {**_public(recipe_id, body), "projection": asdict(projection)}


@router.get("/recipes")
def list_recipes(request: Request, response: Response,
                 principal: str = Depends(authenticated_principal)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        values = [_public(key, RecipeDefinition.model_validate_json(raw))
                  for key, raw in _store(request).list_recipes(principal_id=principal)]
    except ValueError as exc:
        raise HTTPException(503, "Kayıtlı tarif doğrulanamadı.") from exc
    return {"recipes": values}


@router.delete("/recipes/{recipe_id}", status_code=204)
def delete_recipe(recipe_id: UUID, request: Request,
                  principal: str = Depends(authenticated_principal)):
    try:
        _store(request).delete_recipe(principal_id=principal, recipe_id=str(recipe_id))
    except KeyError as exc:
        raise HTTPException(404, "Tarif bulunamadı.") from exc


@router.post("/recipes/{recipe_id}/run")
def run_recipe(recipe_id: UUID, body: RunBody, request: Request, response: Response,
               principal: str = Depends(authenticated_principal)):
    response.headers["Cache-Control"] = "private, no-store"
    store = _store(request)
    try:
        raw = store.get_recipe(principal_id=principal, recipe_id=str(recipe_id))
    except KeyError as exc:
        raise HTTPException(404, "Tarif bulunamadı.") from exc
    if not body.confirmed:
        raise HTTPException(409, "Yerel çalıştırma için açık onay gerekiyor.")
    try:
        definition = RecipeDefinition.model_validate_json(raw)
        projection = _plan(definition, principal=principal, recipe_id=str(recipe_id))
    except ValueError as exc:
        raise HTTPException(503, "Kayıtlı tarif doğrulanamadı.") from exc
    if set(body.inputs) != {step.input_key for step in definition.steps} or any(
        not text.strip() or len(text) > 2000 for text in body.inputs.values()
    ):
        raise HTTPException(422, "Tarif girdileri eksik, fazla veya çok uzun.")
    by_id = {step.key: step for step in definition.steps}
    run_id = "recipe-" + uuid4().hex
    ledger = store.create(workflow_id=run_id, idempotency_key=run_id, principal_id=principal,
                          task_id=str(recipe_id))
    running = store.transition(run_id, expected_version=ledger.version, target=WorkflowStatus.RUNNING)
    results = []
    failed = set()
    for key in projection.ordered_step_ids:
        step = by_id[key]
        if failed.intersection(step.depends_on):
            failed.add(key)
            results.append({"step_id": key, "status": "blocked"})
            continue
        value = body.inputs[step.input_key].strip()
        if step.skill == "decimal":
            result = verify_calculation(value) or verify_calculation(value + " hesapla")
            if result is None:
                failed.add(key)
                results.append({"step_id": key, "status": "invalid_input"})
                continue
            results.append({"step_id": key, "status": "calculated", "result": result.model_dump()})
        elif step.skill == "text-draft":
            results.append({"step_id": key, "status": "draft", "text": value, "sent": False})
    status = WorkflowStatus.FAILED if failed else WorkflowStatus.SUCCEEDED
    store.transition(run_id, expected_version=running.version, target=status,
                     failure_code="recipe_step_rejected" if failed else None)
    return {"run_id": run_id, "state": status.value, "steps": results,
            "external_actions_executed": False, "permissions_changed": False}
