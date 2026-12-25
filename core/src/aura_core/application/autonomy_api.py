"""Local-only API for explicitly requested governed autonomous runs."""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from aura_core.security.http_auth import authenticated_principal


router = APIRouter(prefix="/api/autonomy", tags=["governed-autonomy"])


def _require_local(request: Request) -> None:
    client = request.client
    host = client.host if client is not None else ""
    if host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(status_code=403, detail="Local client required")


class RunRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=1000)
    principal_id: str = Field(min_length=1, max_length=128)
    resource_scope: str = Field(min_length=1, max_length=256)
    confirmed: bool = False


def _runs(request: Request) -> dict:
    runs = getattr(request.app.state, "autonomy_runs", None)
    if runs is None:
        runs = {}
        request.app.state.autonomy_runs = runs
    return runs


@router.post("/runs", status_code=202)
async def start_run(
    body: RunRequest,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    if body.principal_id != principal_id:
        raise HTTPException(status_code=403, detail="Authenticated principal mismatch")
    loop = getattr(request.app.state, "governed_autonomous_loop", None)
    if loop is None:
        raise HTTPException(status_code=503, detail="Governed autonomy is disabled or not configured")
    if not body.confirmed:
        raise HTTPException(status_code=409, detail="Explicit confirmation is required to start autonomous execution")
    if principal_id not in {
        item.strip() for item in __import__("os").getenv("AURA_AUTONOMY_PRINCIPALS", "local_owner").split(",")
        if item.strip()
    }:
        raise HTTPException(status_code=403, detail="Principal is not enabled for autonomous execution")
    run_id = str(uuid4())
    cancel_event = asyncio.Event()

    def record_chain(submissions):
        record["stage_ids"] = tuple(item.task.task_id for item in submissions)
        record["stage_specialists"] = {
            item.task.task_id: item.specialist.role
            for item in submissions if item.specialist is not None
        }

    async def execute():
        try:
            result = await loop.run(
                goal=body.goal, principal_id=principal_id,
                resource_scope=body.resource_scope, cancelled=cancel_event.is_set,
                on_chain=record_chain,
            )
            record["result"] = asdict(result)
            record["state"] = result.status
        except asyncio.CancelledError:
            record["state"] = "cancelled"
            raise
        except Exception as exc:
            record["state"] = "needs_review"
            record["error"] = type(exc).__name__

    record = {
        "run_id": run_id, "principal_id": principal_id,
        "goal": body.goal, "state": "running", "result": None, "error": None,
        "cancel_event": cancel_event, "task": None, "stage_ids": (), "stage_specialists": {},
    }
    record["task"] = asyncio.create_task(execute(), name=f"aura-autonomy-{run_id}")
    _runs(request)[run_id] = record
    return {"run_id": run_id, "state": "running", "note": "Task tools remain subject to MCP Gateway and Permission Engine."}


@router.get("/runs/{run_id}")
async def get_run(
    run_id: str,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    record = _runs(request).get(run_id)
    if record is None or record["principal_id"] != principal_id:
        raise HTTPException(status_code=404, detail="Autonomy run not found")
    return {key: value for key, value in record.items()
            if key not in {"task", "cancel_event", "stage_specialists"}}


@router.post("/runs/{run_id}/cancel")
async def cancel_run(
    run_id: str,
    request: Request,
    principal_id: str = Depends(authenticated_principal),
) -> dict[str, object]:
    _require_local(request)
    record = _runs(request).get(run_id)
    if record is None or record["principal_id"] != principal_id:
        raise HTTPException(status_code=404, detail="Autonomy run not found")
    if record["state"] != "running":
        return {"run_id": run_id, "state": record["state"], "cancel_requested": False}
    record["cancel_event"].set()
    return {"run_id": run_id, "state": "cancellation_requested", "cancel_requested": True}


class StageHoldRequest(BaseModel):
    hold: bool = Field(strict=True)
    revision: int = Field(strict=True, ge=0)


def _stage_view(record) -> dict[str, object]:
    return {
        "task_id": record.task_id,
        "state": record.state.value,
        "revision": record.revision,
        "dependencies": list(record.dependencies),
        "deadline": record.deadline,
    }


def _task_service(request: Request, run_id: str, principal_id: str):
    _require_local(request)
    run = _runs(request).get(run_id)
    if run is None or run["principal_id"] != principal_id:
        raise HTTPException(status_code=404, detail="Autonomy run not found")
    service = getattr(request.app.state, "task_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="Task coordination is not available")
    return service, run


@router.get("/runs/{run_id}/progress")
async def stage_progress(run_id: str, request: Request,
                         principal_id: str = Depends(authenticated_principal)):
    service, run = _task_service(request, run_id, principal_id)
    records = []
    try:
        for task_id in run["stage_ids"]:
            try:
                row = _stage_view(await service.stage_progress(task_id, principal_id=principal_id))
                role = run.get("stage_specialists", {}).get(task_id)
                if role is not None:
                    row["planned_specialist_role"] = role
                records.append(row)
            except KeyError:
                continue  # The accepted plan can precede ledger creation.
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Task ledger is unavailable") from exc
    return {"run_id": run_id, "tasks": records}


@router.put("/runs/{run_id}/tasks/{task_id}/hold")
async def set_stage_hold(run_id: str, task_id: str, body: StageHoldRequest, request: Request,
                         principal_id: str = Depends(authenticated_principal)):
    service, run = _task_service(request, run_id, principal_id)
    if task_id not in run["stage_ids"]:
        raise HTTPException(status_code=404, detail="Task not found")
    if run["state"] != "running" or run["cancel_event"].is_set():
        raise HTTPException(status_code=409, detail="Run is no longer active")
    try:
        record = await service.set_stage_hold(str(task_id), principal_id=principal_id,
                                              hold=body.hold, expected_revision=body.revision)
        return _stage_view(record)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Task not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Task ledger is unavailable") from exc
