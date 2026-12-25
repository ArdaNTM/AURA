"""Public-facing mobile surface: only the device's own session check."""
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from fastapi import APIRouter, HTTPException, Request, Response

from aura_core.application.device_conversations import ConversationConflict, ConversationMissing, DeviceConversationStore, DeviceSessionInactive
from aura_core.security.device_sessions import DeviceSession, DeviceSessionStore, DeviceSessionUnavailable
from aura_core.security.local_only import require_local_http_request


def require_paired_device(request: Request) -> DeviceSession:
    require_local_http_request(request)
    if getattr(request.app.state, "device_sessions_recovery", False) is True:
        raise HTTPException(503, "Device sessions paused for declared recovery")
    store = getattr(request.app.state, "device_sessions", None)
    if not isinstance(store, DeviceSessionStore):
        raise HTTPException(503, "Device sessions unavailable")
    scheme, space, token = request.headers.get("authorization", "").partition(" ")
    if not space or scheme.casefold() != "bearer":
        raise HTTPException(401, "Device bearer required", headers={"WWW-Authenticate": "Bearer"})
    try:
        session = store.verify(token)
    except DeviceSessionUnavailable as exc:
        raise HTTPException(503, "Device sessions unavailable") from exc
    if session is None:
        raise HTTPException(401, "Device bearer required", headers={"WWW-Authenticate": "Bearer"})
    return session


class DeviceChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=1600)
    conversation_id: UUID | None = None
    requires_desktop: bool = False


def configure_device_sessions(
    app, path: str, *,
    reply: Callable[[Request, str, str, list[dict[str, str]]], Awaitable[dict[str, object]]] | None = None,
    task_state: Callable[[str, str], str] | None = None,
    declared_recovery: bool = False,
) -> None:
    """No route by default. Never provision or expose an owner/management route."""
    if not path:
        return
    app.state.device_sessions_recovery = declared_recovery
    app.state.device_sessions = None if declared_recovery else DeviceSessionStore(Path(path))
    router = APIRouter(prefix="/device/v1", tags=["device-session"])

    @router.get("/session")
    def session_status(request: Request, response: Response) -> dict[str, int | bool]:
        pair = require_paired_device(request)
        response.headers["Cache-Control"] = "no-store"
        return {"active": True, "expires_at": pair.expires_at}

    conversations = DeviceConversationStore(app.state.device_sessions)

    def verify(request: Request, response: Response) -> DeviceSession:
        response.headers["Cache-Control"] = "no-store"
        return require_paired_device(request)

    def operation(run):
        try:
            return run()
        except ConversationMissing as exc:
            raise HTTPException(404, "Conversation not found") from exc
        except ConversationConflict as exc:
            raise HTTPException(409, "Conversation unavailable for this operation") from exc
        except DeviceSessionInactive as exc:
            raise HTTPException(401, "Device bearer required", headers={"WWW-Authenticate": "Bearer"}) from exc
        except DeviceSessionUnavailable as exc:
            raise HTTPException(503, "Conversation store unavailable") from exc

    @router.get("/conversations")
    def list_conversations(request: Request, response: Response):
        device = verify(request, response)
        return {"conversations": operation(lambda: conversations.list(device))}

    @router.post("/conversations", status_code=201)
    def create_conversation(request: Request, response: Response):
        device = verify(request, response)
        created = operation(lambda: conversations.create(device))
        return {"id": created.id, "revision": created.revision}

    @router.get("/conversations/{conversation_id}")
    def read_conversation(conversation_id: UUID, request: Request, response: Response):
        device = verify(request, response)
        result = operation(lambda: conversations.read(device, str(conversation_id)))
        return {"id": result.id, "revision": result.revision,
                "messages": [{"role": role, "content": content} for role, content in result.messages]}

    if reply is not None:
        @router.get("/capabilities")
        def device_capabilities(request: Request, response: Response):
            verify(request, response)
            return {"chat": "available", "server_task_status": task_state is not None,
                    "desktop_hardware": "not_connected", "desktop_message": "Masaüstü bu sunucuya bağlı değil."}

        @router.post("/chat")
        async def device_chat(body: DeviceChatRequest, request: Request, response: Response):
            device = verify(request, response)
            if body.requires_desktop:
                raise HTTPException(409, "desktop_not_connected")
            message = body.message.strip()
            if not message:
                raise HTTPException(422, "Message cannot be blank")
            history = operation(lambda: conversations.read(device, str(body.conversation_id))
                                if body.conversation_id is not None else conversations.create(device))
            result = await reply(request, device.owner_id, message, history.assistant_history())
            text = result.get("assistant_reply")
            model = result.get("model")
            if result.get("degraded") or not isinstance(text, str) or not text.strip() or len(text) > 4000:
                raise HTTPException(502, "Complete mobile reply unavailable")
            revision = operation(lambda: conversations.append_exchange(device, history.id, history.revision, message, text))
            return {"assistant_reply": text, "degraded": False,
                    "model": model if isinstance(model, str) else None,
                    "conversation_id": history.id, "revision": revision}

    if task_state is not None:
        @router.get("/tasks/{task_id}")
        def device_task(task_id: str, request: Request, response: Response):
            device = verify(request, response)
            if not task_id or len(task_id) > 128:
                raise HTTPException(404, "Task not found")
            return {"task_id": task_id, "state": task_state(device.owner_id, task_id)}

    app.include_router(router)
