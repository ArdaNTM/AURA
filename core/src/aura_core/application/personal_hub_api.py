"""Local, user-directed knowledge hub through the existing scoped memory Gateway."""
from __future__ import annotations

from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from aura_core.kernel.permissions import AuthorizationDecision, RiskLevel
from aura_core.mcp.gateway import MCPGateway, MCPGatewayRequest
from aura_core.memory.episodic_mcp import CAPABILITIES, TASK_HISTORY_CAPABILITY, ScopedEpisodicMemoryMCP
from aura_core.security.http_auth import authenticated_principal

router = APIRouter(prefix="/api/knowledge/local", tags=["personal knowledge"])
Category = Literal["personal", "research", "document"]


class RememberBody(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)
    category: Category
    text: str = Field(min_length=1, max_length=8000)
    confirmed: bool = False


async def _call(request: Request, principal: str, action: str, arguments: dict) -> dict:
    if request.client is None or request.client.host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(403, "Yalnız yerel bağlantıyla kullanılabilir.")
    gw = getattr(request.app.state, "mcp_gateway", None)
    if getattr(request.app.state, "personal_hub_enabled", False) is not True or not isinstance(gw, MCPGateway):
        raise HTTPException(503, "Kişisel bilgi merkezi etkin değil.")
    if action == "task_history":
        capability = TASK_HISTORY_CAPABILITY
        scope = "memory/task-history/" + quote(principal, safe="")
    else:
        capability = CAPABILITIES[action]
        scope = "memory/episodic/" + quote(principal, safe="")
    try:
        result = await gw.invoke(MCPGatewayRequest(
            request_id="personal-hub:" + str(uuid4()), principal_id=principal,
            capability_id=capability, operation_id=capability, resource_scope=scope,
            risk_level=RiskLevel.MEDIUM if action == "task_history" else RiskLevel.LOW,
            tool_name=action, arguments=arguments,
        ))
    except Exception as exc:
        raise HTTPException(503, "Yerel hafıza kullanılamıyor.") from exc
    if result.decision is not AuthorizationDecision.ALLOW:
        raise HTTPException(403, "Bu hafıza işlemi için açık yetki gerekli.")
    if result.provider_id != ScopedEpisodicMemoryMCP.provider_id or type(result.result) is not dict:
        raise HTTPException(503, "Yerel hafıza sonucu doğrulanamadı.")
    return result.result


@router.post("/records", status_code=201)
async def remember(body: RememberBody, request: Request, response: Response,
                   principal: str = Depends(authenticated_principal)):
    response.headers["Cache-Control"] = "private, no-store"
    if not body.confirmed:
        raise HTTPException(409, "Hafızaya yazmak için açık onay gerekiyor.")
    if not body.text.strip():
        raise HTTPException(422, "Boş kayıt kaydedilemez.")
    result = await _call(request, principal, "remember",
                         {"content": body.text, "kind": "fact" if body.category == "personal" else "episode",
                          "hub_category": body.category})
    if result.get("principal_id") != principal or type(result.get("memory_id")) is not str:
        raise HTTPException(503, "Hafıza yazma sonucu doğrulanamadı.")
    return {"memory_id": result["memory_id"], "category": body.category, "untrusted": True}


@router.get("/records")
async def recall(category: Category, request: Request, response: Response,
                 query: str = Query(default="", max_length=200),
                 principal: str = Depends(authenticated_principal)):
    response.headers["Cache-Control"] = "private, no-store"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in query):
        raise HTTPException(422, "Arama metni geçersiz.")
    result = await _call(request, principal, "recall", {"query": query, "limit": 16, "hub_category": category})
    rows = result.get("records")
    if type(rows) is not list or len(rows) > 16:
        raise HTTPException(503, "Hafıza arama sonucu doğrulanamadı.")
    hits = []
    for row in rows:
        if (type(row) is not dict or row.get("principal_id") != principal or row.get("untrusted") is not True
                or type(row.get("memory_id")) is not str or type(row.get("content")) is not str
                or type(row.get("created_at")) is not str or type(row.get("tags")) not in (tuple, list)
                or ("hub:" + category) not in row["tags"]):
            raise HTTPException(503, "Hafıza kapsamı doğrulanamadı.")
        hits.append({"memory_id": row["memory_id"], "preview": row["content"][:1200],
                     "content_truncated": len(row["content"]) > 1200, "created_at": row["created_at"],
                     "untrusted": True})
    return {"category": category, "hits": hits, "bounded": result.get("bounded") is True}


@router.get("/tasks/{task_id}")
async def task_history(task_id: str, request: Request, response: Response,
                       principal: str = Depends(authenticated_principal)):
    response.headers["Cache-Control"] = "private, no-store"
    if len(task_id) > 128:
        raise HTTPException(422, "Görev kimliği geçersiz.")
    result = await _call(request, principal, "task_history", {"task_id": task_id})
    rows = result.get("records")
    if (result.get("task_id") != task_id or type(rows) is not list or len(rows) > 20
            or any(type(row) is not dict or set(row) != {"content", "created_at", "untrusted"}
                   or row["untrusted"] is not True or type(row["content"]) is not str
                   or len(row["content"]) > 800 or type(row["created_at"]) is not str for row in rows)):
        raise HTTPException(503, "Görev hafızası kapsamı doğrulanamadı.")
    return {"task_id": task_id, "hits": rows}
