from __future__ import annotations

import os

from fastapi import FastAPI
from starlette.routing import WebSocketRoute

from aura_core.application.api import create_api
from aura_core.application.approval_api import router as approval_router
from aura_core.application.event_bridge import EventBusLiveBridge
from aura_core.application.health_api import (
    health,
    health_live,
    health_ready,
    router as health_router,
)
from aura_core.application.live_api import router as live_router
from aura_core.application.live_events import LiveEventBroker
from aura_core.application.ws_api import router as ws_router
from aura_core.application.diagnostics_api import router as provider_diagnostics_router
from aura_core.application.jarvis_api import router as jarvis_router
from aura_core.application.autonomy_api import router as autonomy_router
from aura_core.application.developer_workbench import register_workbench_syntax, router as developer_workbench_router
from aura_core.application.personal_hub_api import router as personal_hub_router
from aura_core.application.episodic_memory import EpisodicMemoryStore
from aura_core.config.storage import StorageMode, storage_mode_from_environment
from aura_core.memory.episodic_mcp import ScopedEpisodicMemoryMCP, register_scoped_memory
from aura_core.application.repeatable_workflows import router as local_recipe_router
from aura_core.application.stage_c_api import router as stage_c_router
from aura_core.application.speech_api import router as speech_router
from aura_core.application.perception_api import router as perception_router
from aura_core.application.disk_warning_api import router as disk_warning_router
from aura_core.application.local_model_readiness_api import readiness_binding, router as local_model_readiness_router
from aura_core.config.backend import BackendConfig
from aura_core.application.email_file_api import router as email_file_router
from aura_core.application.ocr_api import router as ocr_router
from aura_core.application.parametric_object_api import router as parametric_object_router
from aura_core.application.connected_home_api import router as connected_home_router
from aura_core.application.selected_objects_api import router as selected_objects_router
from aura_core.providers.ollama_vision_mcp import register_local_ollama_vision
from aura_core.mcp.gateway import MCPGateway
from aura_core.providers.tesseract_ocr_mcp import register_local_tesseract_ocr
from aura_core.application.hud_api import router as hud_router, TrustedScreenReadSessions
from aura_core.application.ui_event_stream_api import router as ui_event_stream_router
from aura_core.application.jarvis_intelligence import InitiativeEngine, SelfAdaptationEngine
from aura_core.kernel.diagnostics import DiagnosticsService
from aura_core.security.ws_ticket import WebSocketTicketManager


def create_composed_app(
    *,
    config,
    backend_config=None,
    transport=None,
    task_service=None,
    event_bus=None,
    permission_engine=None,
    kernel=None,
    gateway=None,
    approval_store=None,
    storage_mode=None,
) -> FastAPI:
    """
    Canonical AURA HTTP composition root.

    Lifecycle ownership belongs exclusively to the outer/root
    application composition layer.
    """

    app = create_api(
        config=config,
        backend_config=backend_config,
        transport=transport,
        task_service=task_service,
        storage_mode=storage_mode,
    )

    app.state.local_model_readiness = readiness_binding(
        config, backend_config if backend_config is not None else BackendConfig.from_environment(),
        os.getenv("AURA_LOCAL_READINESS_CODE_MODEL", ""),
        os.getenv("AURA_LOCAL_READINESS_VISION_MODEL", ""),
    )
    app.state.kernel = kernel
    app.state.mcp_gateway = gateway
    app.state.permission_engine = permission_engine
    local = (storage_mode or storage_mode_from_environment()) == StorageMode.LOCAL
    if (os.getenv("AURA_WORKBENCH_SYNTAX_ENABLED", "0") == "1" and local
            and kernel is not None and isinstance(gateway, MCPGateway)):
        register_workbench_syntax(kernel)
    app.state.personal_hub_enabled = False
    if (os.getenv("AURA_PERSONAL_HUB_ENABLED", "0") == "1" and local
            and kernel is not None and isinstance(gateway, MCPGateway)):
        memory = getattr(app.state, "episodic_memory", None) or EpisodicMemoryStore.from_environment()
        register_scoped_memory(kernel, ScopedEpisodicMemoryMCP(
            memory, task_memory=lambda: getattr(app.state, "task_memory", None),
        ))
        app.state.episodic_memory = memory
        app.state.personal_hub_enabled = True

    app.state.ocr_provider_configured = False
    ocr_executable = os.getenv("AURA_TESSERACT_EXECUTABLE", "").strip()
    if ocr_executable and kernel is not None and isinstance(gateway, MCPGateway):
        # The existing Kernel registries are shared with the Gateway.
        # Registration accepts no policy and grants no permission.
        register_local_tesseract_ocr(
            services=kernel.service_registry,
            capabilities=kernel.capability_registry,
            providers=kernel.provider_registry,
            executable=ocr_executable,
            tessdata_directory=os.getenv("AURA_TESSERACT_DATA_DIR", "").strip() or None,
        )
        app.state.ocr_provider_configured = True
    app.state.selected_vision_configured = False
    if os.getenv("AURA_SELECTED_VISION_ENABLED") == "1" and kernel is not None and isinstance(gateway, MCPGateway):
        register_local_ollama_vision(
            services=kernel.service_registry, capabilities=kernel.capability_registry,
            providers=kernel.provider_registry,
            model=os.getenv("AURA_VISION_MODEL", "qwen2.5vl:3b"),
            base_url=os.getenv("AURA_VISION_BASE_URL", "http://127.0.0.1:11434"),
        )
        app.state.selected_vision_configured = True
    app.state.approval_store = approval_store
    app.state.hud_trusted_sessions = TrustedScreenReadSessions()
    app.state.self_adaptation = SelfAdaptationEngine()
    app.state.initiative_engine = InitiativeEngine()

    broker = getattr(
        app.state,
        "live_events",
        None,
    )

    if not isinstance(
        broker,
        LiveEventBroker,
    ):
        broker = LiveEventBroker()
        app.state.live_events = broker

    # WebSocket is an optional transport: a missing secret must not prevent
    # the authenticated HTTP API from starting. No token means no ticket
    # issuer; /api/ws/ticket returns 503 and WebSocket routes reject clients.
    # A configured but invalid secret still raises in WebSocketTicketManager.
    ws_secret = os.getenv("AURA_EVENT_STREAM_TOKEN")
    app.state.ws_ticket_manager = (
        WebSocketTicketManager(secret=ws_secret) if ws_secret else None
    )

    app.include_router(health_router)
    app.include_router(provider_diagnostics_router)
    app.include_router(jarvis_router)
    app.include_router(autonomy_router)
    app.include_router(developer_workbench_router)
    app.include_router(local_recipe_router)
    app.include_router(personal_hub_router)
    app.include_router(stage_c_router)
    app.include_router(speech_router)
    app.include_router(perception_router)
    app.include_router(ocr_router)
    app.include_router(parametric_object_router)
    app.include_router(connected_home_router)
    app.include_router(selected_objects_router)
    app.include_router(email_file_router)
    app.include_router(local_model_readiness_router)
    app.include_router(disk_warning_router)
    app.include_router(hud_router)
    app.include_router(ui_event_stream_router)
    app.include_router(approval_router)
    app.include_router(ws_router)
    app.include_router(live_router)

    app.state.event_bridge = (
        EventBusLiveBridge(
            event_bus,
            broker,
            suggestion_store=app.state.proactive_suggestions,
            initiative_engine=app.state.initiative_engine,
            adaptation_engine=app.state.self_adaptation,
        )
        if event_bus is not None
        else None
    )

    app.state.learning_scheduler = None

    aura_paths = {
        getattr(route, "path", None)
        for route in app.routes
    }

    if "/api/health" not in aura_paths:
        app.add_api_route(
            "/api/health",
            health,
            methods=["GET"],
            tags=["health"],
        )

    aura_paths = {
        getattr(route, "path", None)
        for route in app.routes
    }

    if "/api/health/live" not in aura_paths:
        app.add_api_route(
            "/api/health/live",
            health_live,
            methods=["GET"],
            tags=["health"],
        )

    aura_paths = {
        getattr(route, "path", None)
        for route in app.routes
    }

    if "/api/health/ready" not in aura_paths:
        app.add_api_route(
            "/api/health/ready",
            health_ready,
            methods=["GET"],
            tags=["health"],
        )

    if "/api/diagnostics" not in {
        getattr(route, "path", None)
        for route in app.routes
    }:

        def _aura_diagnostics() -> dict:
            active_kernel = getattr(
                app.state,
                "kernel",
                None,
            )

            if active_kernel is None:
                return {
                    "status": "unavailable",
                    "reason": "kernel_not_initialized",
                }

            service_registry = getattr(
                active_kernel,
                "service_registry",
                None,
            )

            capability_registry = getattr(
                active_kernel,
                "capability_registry",
                None,
            )

            health_monitor = getattr(
                active_kernel,
                "health_monitor",
                None,
            )

            permission_engine = getattr(
                active_kernel,
                "permission_engine",
                None,
            )

            event_bus = getattr(
                active_kernel,
                "event_bus",
                None,
            )

            if (
                service_registry is None
                or capability_registry is None
                or health_monitor is None
                or permission_engine is None
                or event_bus is None
            ):
                return {
                    "status": "degraded",
                    "reason": "kernel_components_not_available",
                }

            diagnostics_service = DiagnosticsService(
                active_kernel.config,
                service_registry,
                capability_registry,
                health_monitor,
                permission_engine,
                event_bus,
            )

            snapshot = diagnostics_service.snapshot()

            return {
                "status": "ok",
                "generated_at": snapshot.generated_at.isoformat(),
                "configuration": snapshot.configuration,
                "services": list(snapshot.services),
                "capabilities": list(snapshot.capabilities),
                "health": list(snapshot.health),
                "authorization": snapshot.authorization,
                "events": snapshot.events,
                "warnings": list(snapshot.warnings),
            }

        app.add_api_route(
            "/api/diagnostics",
            _aura_diagnostics,
            methods=["GET"],
            tags=["diagnostics"],
        )

    return app
