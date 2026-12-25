"""Public-facing mobile surface: only the device's own session check."""
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response

from aura_core.security.device_sessions import DeviceSession, DeviceSessionStore, DeviceSessionUnavailable
from aura_core.security.local_only import require_local_http_request


def require_paired_device(request: Request) -> DeviceSession:
    require_local_http_request(request)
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


def configure_device_sessions(app, path: str) -> None:
    """No route by default. Never provision or expose an owner/management route."""
    if not path:
        return
    app.state.device_sessions = DeviceSessionStore(Path(path))
    router = APIRouter(prefix="/device/v1", tags=["device-session"])

    @router.get("/session")
    def session_status(request: Request, response: Response) -> dict[str, int | bool]:
        pair = require_paired_device(request)
        response.headers["Cache-Control"] = "no-store"
        return {"active": True, "expires_at": pair.expires_at}

    app.include_router(router)
