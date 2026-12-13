from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import logging
import os
import re
from datetime import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from aura_core.agent.runtime import AgentExecutor
from aura_core.application.composition import create_composed_app
from aura_core.application.jarvis_subsystems import compose_jarvis_subsystems
from aura_core.application.capability_center import FeatureCatalog, router as capability_center_router
from aura_core.application.event_bus_runtime import EventBusRuntime
from aura_core.application.event_driven_orchestration import EventDrivenOrchestrationCoordinator
from aura_core.application.capability_discovery import DynamicCapabilityDiscovery
from aura_core.application.tasks import AgentTaskService
from aura_core.application.task_memory import TaskMemoryCoordinator
from aura_core.application.task_state_machine import TaskStateMachine
from aura_core.application.autonomy_composition import compose_governed_autonomy
from aura_core.evolution.evolution_gateway import EvolutionReviewGateway
from aura_core.evolution.self_discovery import (
    PublicGitHubDiscoveryMCPProvider, PublicCatalogDiscoveryMCPProvider,
    SelfDiscoveryEngine, CATALOG_CAPABILITY, CATALOG_TOOL, CATALOG_SCOPE,
    CAPABILITY_ID as DISCOVERY_CAPABILITY, TOOL_NAME as DISCOVERY_TOOL,
    SCOPE as DISCOVERY_SCOPE,
)
from aura_core.evolution.continuous_evolution import ContinuousEvolutionController
from aura_core.evolution.self_discovery_api import router as self_discovery_router
from aura_core.evolution.external_staging import (
    EvolutionWorkspace, GitHubStagingMCPProvider,
    CAPABILITY as STAGE_CAPABILITY, TOOL as STAGE_TOOL,
    local_staging_policy,
)
from aura_core.application.autonomous_adapters import AllowedOperation, CapabilityDrivenPlanner
from aura_core.application.local_model_preload import preload_local_chat_model
from aura_core.application.ollama_completion import OllamaJSONCompletionProvider
from aura_core.application.local_synthesis_mcp import (
    LocalSynthesisMCPProvider, CAPABILITY as SYNTH_CAPABILITY, TOOL as SYNTH_TOOL,
)
from aura_core.application.stage_c_runtime import StageCLedger, StageCController
from aura_core.mcp.stage_c_browser import OriginGuard, PlaywrightSessions, BrowserControlMCPProvider
from aura_core.application.full_duplex_session import (
    EventBusAudioPlayer, shared_whisper_recognizer, FullDuplexSessionManager,
    GatewaySpeechSynthesizer, ProactiveNotifier, ControlledVisionService,
)
from aura_core.voice.sherpa_onnx import SherpaOnnxRecognizer
from aura_core.application.vision_adapters import DesktopScreenCapture, OllamaVisionProvider
from aura_core.application.live_svg_chart import (
    GovernedLiveSVGChart, live_svg_chart_router, register_live_svg_chart,
)
from aura_core.application.live_task_panel import (
    GovernedLiveTaskPanel, live_task_panel_router, register_live_task_panel,
)
from aura_core.providers.managed_applications_mcp import (
    GovernedManagedApplications, load_managed_app_manifest,
    managed_applications_router, register_managed_applications,
)
from aura_core.providers.docker_terminal_mcp import (
    GovernedDockerTerminal, load_terminal_config, register_docker_terminal,
    terminal_router,
)
from aura_core.application.governed_command_sequences import (
    GovernedCommandSequences, register_command_sequences, sequence_router,
)
from aura_core.config.kernel import KernelConfig
from aura_core.config.storage import StorageMode, storage_mode_from_environment, validate_storage_mode
from aura_core.enterprise.policy_bundle import PolicyBundle
from aura_core.enterprise.approval_store import SQLiteApprovalStore
from aura_core.enterprise.runtime_controls import HashChainAuditLedger
from aura_core.mcp.graph_memory_provider import GraphMemoryMCPProvider
from aura_core.memory.graph_store import SQLiteGraphStore, PostgreSQLGraphStore
from aura_core.application.windows_screen_driver import WindowsDesktopInputDriver, DesktopVLMAdapter
from aura_core.mcp.screen_control_provider import ScreenControlMCPProvider
from aura_core.mcp.screen_read_provider import ScreenReadMCPProvider
from aura_core.mcp.hud_media_provider import WikimediaMediaMCPProvider
from aura_core.providers.local_vision import LocalOllamaVisionProvider
from aura_core.application.swarm_orchestration import SwarmOrchestrator
from aura_core.enterprise.postgresql_approval_store import PostgreSQLApprovalStore
from aura_core.enterprise.postgresql_workflow_store import PostgreSQLWorkflowStore
from aura_core.application.postgresql_task_state_machine import PostgreSQLTaskStateMachine
from aura_core.application.postgresql_task_memory import PostgreSQLTaskMemoryCoordinator
from aura_core.memory.postgresql_hierarchical_memory import PostgreSQLHierarchicalMemory
from aura_core.persistence.remote_checkpoint_artifacts import RemoteCheckpointArtifacts
from aura_core.storage.s3_object_storage import S3ObjectStorage
from aura_core.enterprise.workflow_store import SQLiteWorkflowStore
from aura_core.security.http_auth import load_http_auth_config
from aura_core.kernel.permissions import (
    AuthorizationDecision,
    AuthorizationLevel,
    PermissionPolicy,
    RiskLevel,
)
from aura_core.kernel.runtime import AuraKernel
from aura_core.kernel.events import KernelEvent
from aura_core.kernel.capabilities import CapabilityCategory, CapabilityDefinition, ProviderType
from aura_core.kernel.health import HealthReport
from aura_core.kernel.services import ServiceCategory, ServiceDefinition, ServiceState
from aura_core.mcp.gateway import MCPGateway
from aura_core.mcp.provider import ProviderDefinition
from aura_core.mcp.codeact_provider import CodeActSandboxMCPProvider
from aura_core.memory.tiered_memory_mcp import TieredMemoryMCPProvider
from aura_core.application.reflection_service import ReflectionService
from aura_core.skills.agent_skills_mcp import AgentSkillsMCPRegistry
from aura_core.mcp.mcp_provider import MCPProvider
from aura_core.mcp.tool_registry import MCPToolRegistry
from aura_core.research.config import ResearchMCPConfig
from aura_core.filesystem.config import LocalFilesystemMCPConfig
from aura_core.filesystem.provider_bootstrap import register_local_filesystem_mcp
from aura_core.research.provider_bootstrap import (
    register_research_mcp,
    install_local_research_policies,
)
from aura_core.tts.config import KokoroMCPConfig
from aura_core.tts.offline_voice import OfflineVoiceConfig
from aura_core.tts.provider_bootstrap import register_kokoro_mcp
from aura_core.voice.sherpa_onnx import SherpaOnnxConfig


logger = logging.getLogger(
    "aura_core.lifecycle"
)



class VisualizationPlanService:
    """Registry marker for the deterministic, UI-only visualization plan."""

def _load_policy_bundle_from_environment() -> PolicyBundle | None:
    """Load the configured policy bundle and enforce an optional semantic digest pin."""
    policy_bundle_path = os.getenv("AURA_POLICY_BUNDLE_PATH", "").strip()
    expected_digest = os.getenv("AURA_POLICY_BUNDLE_SHA256", "").strip()

    if expected_digest and not policy_bundle_path:
        raise ValueError("AURA_POLICY_BUNDLE_SHA256 requires AURA_POLICY_BUNDLE_PATH")
    if expected_digest and re.fullmatch(r"[0-9a-fA-F]{64}", expected_digest) is None:
        raise ValueError("AURA_POLICY_BUNDLE_SHA256 must be a 64-character hexadecimal SHA-256 digest")
    if not policy_bundle_path:
        return None

    # A configured path is fail-closed. The optional pin is checked against the
    # canonical policy digest, so formatting/BOM differences do not change policy identity.
    policy_bundle = PolicyBundle.from_json_file(policy_bundle_path)
    if expected_digest and not hmac.compare_digest(
        policy_bundle.digest, expected_digest.casefold()
    ):
        raise ValueError("Policy bundle digest does not match AURA_POLICY_BUNDLE_SHA256")
    return policy_bundle


def _load_approval_fingerprint_key() -> bytes | None:
    """Load an optional base64 HMAC key; approvals stay disabled if it is absent."""
    encoded = os.getenv("AURA_APPROVAL_FINGERPRINT_KEY", "").strip()
    if not encoded:
        return None
    try:
        key = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise RuntimeError(
            "AURA_APPROVAL_FINGERPRINT_KEY must be valid base64"
        ) from exc
    if len(key) < 32:
        raise RuntimeError(
            "AURA_APPROVAL_FINGERPRINT_KEY must decode to at least 32 bytes"
        )
    return key


def build_app() -> FastAPI:
    # Keep the remote rollout gate authoritative; once released, the remote branch
    # below selects only remote stores and never constructs SQLite persistence.
    validate_storage_mode()
    storage_mode = storage_mode_from_environment()
    kernel_config = KernelConfig.from_environment()
    policy_bundle = _load_policy_bundle_from_environment()
    kernel = AuraKernel(kernel_config, policy_bundle=policy_bundle)
    kernel.bootstrap()

    if (
        kernel.capability_registry is None
        or kernel.provider_registry is None
        or kernel.permission_engine is None
        or kernel.service_registry is None
    ):
        raise RuntimeError(
            "AURA kernel registries were not initialized"
        )

    # Explicitly index all 117 bounded-v1 source features without pretending
    # they are active MCP tools. Informational CapabilityRegistry entries are
    # non-resolvable; executable providers are attached only by their actual
    # existing register_* implementations, with no implicit policy grant.
    feature_catalog = FeatureCatalog()
    feature_catalog.register(
        services=kernel.service_registry,
        providers=kernel.provider_registry,
        capabilities=kernel.capability_registry,
    )

    visualization_service_id = "aura:visualization_planner:0.1.0"
    kernel.service_registry.register(
        ServiceDefinition(
            name="visualization_planner",
            version="0.1.0",
            provider="aura",
            category=ServiceCategory.KERNEL,
            capabilities={"3d.visualize"},
            tags={"foundation", "presentation"},
        ),
        VisualizationPlanService(),
    )
    kernel.capability_registry.register(
        CapabilityDefinition(
            capability_id="3d.visualize",
            name="3D Visualization Plan",
            version="1.0.0",
            description="Creates a deterministic UI-only procedural visualization plan.",
            provider_id=visualization_service_id,
            provider_type=ProviderType.CORE,
            category=CapabilityCategory.VISUALIZATION,
            required_permissions=frozenset(),
        )
    )
    sandbox_service_id = "aura:python_sandbox:0.1.0"
    kernel.service_registry.register(
        ServiceDefinition(
            name="python_sandbox",
            version="0.1.0",
            provider="aura",
            category=ServiceCategory.KERNEL,
            capabilities={"sandbox.python.execute"},
            tags={"sandbox", "isolated-execution"},
        ),
        object(),
    )
    kernel.capability_registry.register(
        CapabilityDefinition(
            capability_id="sandbox.python.execute",
            name="Isolated Python Draft Execution",
            version="1.0.0",
            description="Executes untrusted Python only in a digest-pinned, network-isolated container after explicit authorization.",
            provider_id=sandbox_service_id,
            provider_type=ProviderType.CORE,
            category=CapabilityCategory.CODING,
            required_permissions=frozenset({"sandbox.python.execute"}),
        )
    )
    research_config = ResearchMCPConfig.from_env()
    kokoro_config = KokoroMCPConfig.from_env()
    offline_voice_config = OfflineVoiceConfig.from_environment()
    filesystem_config = LocalFilesystemMCPConfig.from_env()
    research_tools = MCPToolRegistry()
    tts_tools = MCPToolRegistry()
    filesystem_tools = MCPToolRegistry()

    http_bearer_token, http_principal_id = load_http_auth_config()
    approval_fingerprint_key = _load_approval_fingerprint_key()
    approval_store = None
    task_state_machine = None
    workflow_store = None
    task_memory = None
    checkpoint_artifacts = None
    startup_stores = []
    remote_objects = None

    if storage_mode is StorageMode.REMOTE:
        database_url = os.getenv("AURA_DATABASE_URL", "").strip()
        if not database_url:
            raise RuntimeError("AURA_DATABASE_URL is required in remote storage mode")
        task_state_machine = PostgreSQLTaskStateMachine(database_url, event_bus=kernel.event_bus)
        workflow_store = PostgreSQLWorkflowStore(database_url)
        task_memory_store = PostgreSQLHierarchicalMemory(database_url)
        task_memory = PostgreSQLTaskMemoryCoordinator(task_memory_store)
        if approval_fingerprint_key is not None:
            approval_store = PostgreSQLApprovalStore(database_url)
        remote_objects = S3ObjectStorage(
            endpoint_url=os.environ["AURA_OBJECT_STORAGE_ENDPOINT"],
            bucket=os.environ["AURA_OBJECT_STORAGE_BUCKET"],
            access_key=os.getenv("AURA_OBJECT_STORAGE_ACCESS_KEY", os.getenv("AURA_OBJECT_STORAGE_ACCESS_KEY_ID", "")),
            secret_key=os.getenv("AURA_OBJECT_STORAGE_SECRET_KEY", os.getenv("AURA_OBJECT_STORAGE_SECRET_ACCESS_KEY", "")),
            region=os.getenv("AURA_OBJECT_STORAGE_REGION", "us-east-1"),
            session_token=os.getenv("AURA_OBJECT_STORAGE_SESSION_TOKEN"),
        )
        checkpoint_artifacts = RemoteCheckpointArtifacts(remote_objects, workflow_store)
        startup_stores = [task_state_machine, workflow_store, task_memory]
        if approval_store is not None:
            startup_stores.append(approval_store)
    else:
        if approval_fingerprint_key is not None:
            approval_database_path = os.getenv(
                "AURA_APPROVAL_DB_PATH",
                os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")), "AURA", "approvals.sqlite3"),
            )
            os.makedirs(os.path.dirname(os.path.abspath(approval_database_path)), exist_ok=True)
            approval_store = SQLiteApprovalStore(approval_database_path)

        task_database_path = os.getenv(
            "AURA_TASK_DB_PATH",
            str(os.getenv("LOCALAPPDATA", os.path.expanduser("~"))) + "/AURA/tasks.sqlite3",
        )
        task_state_machine = TaskStateMachine(task_database_path, event_bus=kernel.event_bus)
        workflow_database_path = os.getenv(
            "AURA_WORKFLOW_DB_PATH",
            str(os.getenv("LOCALAPPDATA", os.path.expanduser("~"))) + "/AURA/workflows.sqlite3",
        )
        os.makedirs(os.path.dirname(os.path.abspath(workflow_database_path)), exist_ok=True)
        workflow_store = SQLiteWorkflowStore(workflow_database_path)
        task_memory = TaskMemoryCoordinator.from_environment()

    # Local mode uses durable SQLite, remote mode uses PostgreSQL only.
    # Remote graph initialization participates in the existing startup rollback.
    if storage_mode is StorageMode.REMOTE:
        graph_store = PostgreSQLGraphStore(database_url)
        startup_stores.append(graph_store)
    else:
        graph_path = os.getenv(
            "AURA_GRAPH_DB_PATH",
            os.path.join(os.getenv("LOCALAPPDATA", os.path.expanduser("~")),
                         "AURA", "graph-memory.sqlite3"),
        )
        graph_store = SQLiteGraphStore(graph_path)

    # Stage C opt-in is independent of generic autonomy and never authorizes tools.
    stage_c_enabled = os.getenv("AURA_STAGE_C_ENABLED", "0").strip() == "1"
    stage_c_browser_enabled = os.getenv("AURA_STAGE_C_BROWSER_ENABLED", "0").strip() == "1"
    if stage_c_browser_enabled and not stage_c_enabled:
        raise RuntimeError("BrowserControl requires AURA_STAGE_C_ENABLED=1")
    if stage_c_enabled and approval_store is None:
        raise RuntimeError("Stage C requires the existing fingerprint-bound ApprovalStore")
    browser_sessions = None
    browser_provider = None
    if stage_c_browser_enabled:
        if os.getenv("AURA_STAGE_C_EGRESS_ISOLATED", "0").strip() != "1":
            raise RuntimeError("BrowserControl requires explicitly isolated network egress")
        # Application-only DNS checks do not prevent rebinding. The browser is
        # fail-closed unless an authenticated pinned-IP CONNECT proxy and
        # independently enforced OS/VM network isolation are provisioned.
        if os.getenv("AURA_STAGE_C_EGRESS_FIREWALL_CONFIRMED", "0").strip() != "1":
            raise RuntimeError("BrowserControl requires operator-verified VM firewall isolation")
        proxy_server = os.getenv("AURA_STAGE_C_EGRESS_PROXY_URL", "").strip()
        proxy_token = os.getenv("AURA_STAGE_C_EGRESS_PROXY_TOKEN", "").strip()
        raw_origins = os.getenv("AURA_STAGE_C_BROWSER_ORIGINS", "")
        guard = OriginGuard(tuple(v.strip() for v in raw_origins.split(",") if v.strip()))
        browser_sessions = PlaywrightSessions(
            guard, proxy_server=proxy_server, proxy_token=proxy_token,
        )
        if browser_sessions._proxy is None:
            raise RuntimeError("BrowserControl requires an authenticated pinned CONNECT proxy")
        browser_provider = BrowserControlMCPProvider(browser_sessions)
        kernel.permission_engine.add_policy(PermissionPolicy(
            policy_id="local-owner:stage-c:browser",
            policy_version="1.0.0",
            principal_id=http_principal_id,
            capability_id="BrowserControl", operation_id="BrowserControl",
            resource_scope="local_default",
            authorization_level=AuthorizationLevel.USER_APPROVAL_REQUIRED,
            decision=AuthorizationDecision.REQUIRE_APPROVAL,
        ))

    # Desktop control is disabled unless explicitly configured with an
    # interactive ApprovalStore. Enabling it on unsupported platforms aborts.
    screen_control_enabled = os.getenv(
        "AURA_SCREEN_CONTROL_ENABLED", "0"
    ).strip().casefold() in {"1", "true", "yes", "on"}
    screen_control_provider = ScreenControlMCPProvider()
    if screen_control_enabled:
        if approval_store is None:
            raise RuntimeError("ScreenControl requires AURA_APPROVAL_FINGERPRINT_KEY and ApprovalStore")
        screen_control_provider = ScreenControlMCPProvider(
            vision=DesktopVLMAdapter(
                DesktopScreenCapture(),
                OllamaVisionProvider(
                    base_url=os.getenv("AURA_OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
                    model=os.getenv("AURA_VISION_MODEL", "qwen3-vl"),
                    timeout_seconds=float(os.getenv("AURA_VISION_TIMEOUT_SECONDS", "30")),
                ),
            ),
            input_driver=WindowsDesktopInputDriver(),
        )
        kernel.permission_engine.add_policy(PermissionPolicy(
            policy_id="local-owner:screen-control:interactive",
            policy_version="1.0.0",
            principal_id=http_principal_id,
            capability_id="ScreenControl", operation_id="ScreenControl",
            resource_scope="local_default",
            authorization_level=AuthorizationLevel.USER_APPROVAL_REQUIRED,
            decision=AuthorizationDecision.REQUIRE_APPROVAL,
        ))

    # Independent ScreenRead capability: never authorize pixel capture through
    # ScreenControl or through the old direct-perception path.
    screen_read_enabled = os.getenv("AURA_SCREEN_READ_ENABLED", "0").strip().casefold() in {
        "1", "true", "yes", "on"
    }
    screen_read_provider = ScreenReadMCPProvider()
    if screen_read_enabled:
        if approval_store is None:
            raise RuntimeError(
                "ScreenRead requires AURA_APPROVAL_FINGERPRINT_KEY and ApprovalStore"
            )
        screen_read_provider = ScreenReadMCPProvider(
            capture=DesktopScreenCapture(),
            describer=LocalOllamaVisionProvider(
                model=os.getenv("AURA_VISION_MODEL", "qwen2.5vl:3b"),
                base_url=os.getenv("AURA_OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
                timeout=float(os.getenv("AURA_VISION_TIMEOUT_SECONDS", "150")),
            ),
        )
        kernel.permission_engine.add_policy(PermissionPolicy(
            policy_id="local-owner:screen-read:interactive",
            policy_version="1.0.0",
            principal_id=http_principal_id,
            capability_id="ScreenRead", operation_id="ScreenRead",
            resource_scope="local_default",
            authorization_level=AuthorizationLevel.USER_APPROVAL_REQUIRED,
            decision=AuthorizationDecision.REQUIRE_APPROVAL,
        ))

    # Explicit local-owner search is read-only and cannot use screen-derived prompts.
    kernel.permission_engine.add_policy(PermissionPolicy(
        policy_id="local-owner:hud-media:search",
        policy_version="1.0.0",
        principal_id=http_principal_id,
        capability_id="HUDMediaSearch", operation_id="HUDMediaSearch",
        resource_scope="commons_public_query",
        authorization_level=AuthorizationLevel.READ,
        decision=AuthorizationDecision.ALLOW,
    ))

    # Register governed MCP adapters through the Kernel registries.
    memory_service = ServiceDefinition(
        name="tiered_memory_mcp", version="1.0.0", provider="aura",
        category=ServiceCategory.MCP,
        capabilities={"memory.core.append", "memory.core.read", "memory.archival.append", "memory.archival.search"},
        tags={"memory", "mcp", "governed"},
    )
    memory_provider_id = "aura.tiered-memory"
    memory_provider = TieredMemoryMCPProvider(task_memory.store)
    kernel.service_registry.register(memory_service, memory_provider)
    kernel.provider_registry.register(
        ProviderDefinition(provider_id=memory_provider_id, name="Tiered Memory MCP",
            version="1.0.0", service_id=memory_service.service_id,
            description="Principal-scoped core and archival memory"),
        memory_provider,
    )
    for cap_id, tool_name, risk in (
        ("memory.core.append", "core_memory_append", "medium"),
        ("memory.core.read", "core_memory_read", "low"),
        ("memory.archival.append", "archival_memory_append", "medium"),
        ("memory.archival.search", "archival_memory_search", "low"),
    ):
        kernel.capability_registry.register(CapabilityDefinition(
            capability_id=cap_id, name=tool_name, version="1.0.0",
            description="Governed tiered-memory MCP operation",
            provider_id=memory_provider_id, provider_type=ProviderType.MCP,
            category=CapabilityCategory.MEMORY, tool_name=tool_name, risk_level=risk,
            required_permissions=frozenset({cap_id}),
        ))

    codeact_service = ServiceDefinition(
        name="codeact_sandbox_mcp", version="1.0.0", provider="aura",
        category=ServiceCategory.MCP, capabilities={"sandbox.codeact.execute"},
        tags={"sandbox", "docker", "mcp", "high-risk"},
    )
    codeact_provider_id = "aura.codeact-sandbox"
    codeact_provider = CodeActSandboxMCPProvider()
    kernel.service_registry.register(codeact_service, codeact_provider)
    kernel.provider_registry.register(
        ProviderDefinition(provider_id=codeact_provider_id, name="CodeAct Docker Sandbox",
            version="1.0.0", service_id=codeact_service.service_id,
            description="Digest-pinned isolated Docker execution"),
        codeact_provider,
    )
    kernel.capability_registry.register(CapabilityDefinition(
        capability_id="sandbox.codeact.execute", name="CodeAct Sandbox Execute",
        version="1.0.0", description="Execute untrusted code in isolated Docker",
        provider_id=codeact_provider_id, provider_type=ProviderType.MCP,
        category=CapabilityCategory.CODING, tool_name="codeact_execute",
        risk_level="high", required_permissions=frozenset({"sandbox.codeact.execute"}),
    ))

    gateway_audit_ledger = HashChainAuditLedger()
    # Registration declares availability, never grants authorization.
    for provider_id, service_name, instance, definitions in (
        ("aura.graph-memory", "graph_memory_mcp", GraphMemoryMCPProvider(graph_store), (
            ("memory.graph.query", "graph_memory_query", "low", CapabilityCategory.MEMORY),
            ("memory.graph.insert", "graph_memory_insert", "medium", CapabilityCategory.MEMORY),
        )),
        ("aura.hud-media", "hud_media_mcp", WikimediaMediaMCPProvider(), (
            ("HUDMediaSearch", "hud_media_search", "low", CapabilityCategory.VISUALIZATION),
        )),
        ("aura.screen-read", "screen_read_mcp", screen_read_provider, (
            ("ScreenRead", "screen_read", "high", CapabilityCategory.VISION),
        )),
        ("aura.screen-control", "screen_control_mcp", screen_control_provider, (
            ("ScreenControl", "screen_control", "high", CapabilityCategory.AUTOMATION),
        )),
    ) + ((("aura.stage-c.browser-control", "browser_control_mcp", browser_provider, (
        ("BrowserControl", "browser_action", "high", CapabilityCategory.AUTOMATION),
    )),) if browser_provider is not None else ()):
        service = ServiceDefinition(
            name=service_name, version="1.0.0", provider="aura",
            category=ServiceCategory.MCP,
            capabilities=frozenset(row[0] for row in definitions),
            tags={"governed", "mcp"},
        )
        kernel.service_registry.register(service, instance)
        kernel.provider_registry.register(ProviderDefinition(
            provider_id=provider_id, name=service_name, version="1.0.0",
            service_id=service.service_id,
        ), instance)
        for cap_id, tool, risk, category in definitions:
            kernel.capability_registry.register(CapabilityDefinition(
                capability_id=cap_id, name=tool, version="1.0.0",
                description="Gateway-governed MCP capability",
                provider_id=provider_id, provider_type=ProviderType.MCP,
                category=category, tool_name=tool, risk_level=risk,
                required_permissions=frozenset({cap_id}),
            ))

    # User opt-in: public GitHub metadata lookup is itself an MCP operation.
    # Read-only policy is narrow to local Owner and fixed public-github scope.
    self_discovery_enabled = (
        storage_mode is StorageMode.LOCAL
        and os.getenv("AURA_SELF_DISCOVERY_ENABLED", "1").strip() == "1"
        and http_principal_id == "local_owner"
    )
    if self_discovery_enabled:
        discovery_provider = PublicGitHubDiscoveryMCPProvider()
        discovery_service = ServiceDefinition(
            name="github_discovery_mcp", version="1.0.0", provider="aura",
            category=ServiceCategory.MCP,
            capabilities=frozenset({DISCOVERY_CAPABILITY}),
            tags={"public", "read-only", "review-only"},
        )
        kernel.service_registry.register(discovery_service, discovery_provider)
        kernel.provider_registry.register(ProviderDefinition(
            provider_id="aura.github-discovery", name="Public GitHub Discovery",
            version="1.0.0", service_id=discovery_service.service_id,
        ), discovery_provider)
        kernel.capability_registry.register(CapabilityDefinition(
            capability_id=DISCOVERY_CAPABILITY, name="GitHub Public Repository Search",
            version="1.0.0",
            description="Read-only public repository metadata; never downloads executable code",
            provider_id="aura.github-discovery", provider_type=ProviderType.MCP,
            category=CapabilityCategory.RESEARCH, tool_name=DISCOVERY_TOOL,
            risk_level="low", required_permissions=frozenset({DISCOVERY_CAPABILITY}),
        ))
        kernel.permission_engine.add_policy(PermissionPolicy(
            policy_id="local-owner:github-discovery:read-only",
            policy_version="1.0.0", principal_id="local_owner",
            capability_id=DISCOVERY_CAPABILITY, operation_id=DISCOVERY_CAPABILITY,
            resource_scope=DISCOVERY_SCOPE, authorization_level=AuthorizationLevel.READ,
            decision=AuthorizationDecision.ALLOW,
        ))

        # Registry/PyPI public metadata is independently gated by MCPGateway.
        catalog_provider = PublicCatalogDiscoveryMCPProvider()
        catalog_service = ServiceDefinition(
            name="public_catalog_discovery_mcp", version="1.0.0", provider="aura",
            category=ServiceCategory.MCP,
            capabilities=frozenset({CATALOG_CAPABILITY}),
            tags={"public", "read-only", "review-only"},
        )
        kernel.service_registry.register(catalog_service, catalog_provider)
        kernel.provider_registry.register(ProviderDefinition(
            provider_id="aura.public-mcp-catalog", name="Public MCP Catalog",
            version="1.0.0", service_id=catalog_service.service_id,
        ), catalog_provider)
        kernel.capability_registry.register(CapabilityDefinition(
            capability_id=CATALOG_CAPABILITY, name="Public MCP Registry and PyPI Discovery",
            version="1.0.0",
            description="Fixed origin metadata corroborated by public GitHub source",
            provider_id="aura.public-mcp-catalog",
            provider_type=ProviderType.MCP, category=CapabilityCategory.RESEARCH,
            tool_name=CATALOG_TOOL, risk_level="low",
            required_permissions=frozenset({CATALOG_CAPABILITY}),
        ))
        kernel.permission_engine.add_policy(PermissionPolicy(
            policy_id="local-owner:mcp-public-catalog:read-only",
            policy_version="1.0.0", principal_id="local_owner",
            capability_id=CATALOG_CAPABILITY, operation_id=CATALOG_CAPABILITY,
            resource_scope=CATALOG_SCOPE, authorization_level=AuthorizationLevel.READ,
            decision=AuthorizationDecision.ALLOW,
        ))

    evolution_workspace = None
    if (storage_mode is StorageMode.LOCAL
            and (self_discovery_enabled and
                 os.getenv("AURA_EVOLUTION_AUTO_STAGE", "1").strip() == "1"
                 or os.getenv("AURA_EVOLUTION_AUTO_ACTIVATE", "0").strip() == "1")):
        # No checkout or system writes: only bounded inert evidence outside JAS.
        # Security trust is never established by this static scan.
        root_path = os.getenv("AURA_EVOLUTION_ROOT", "").strip()
        if not root_path:
            root_path = (r"D:\AURA\Evolution" if os.name == "nt"
                         else str(Path.home() / ".local/share/aura/evolution"))
        evolution_workspace = EvolutionWorkspace(root_path)
        stage_provider = GitHubStagingMCPProvider(workspace=evolution_workspace)
        stage_service = ServiceDefinition(
            name="github_static_staging", version="1.0.0", provider="aura",
            category=ServiceCategory.MCP, capabilities=frozenset({STAGE_CAPABILITY}),
            tags={"inert", "external-workspace", "no-execution"},
        )
        kernel.service_registry.register(stage_service, stage_provider)
        kernel.provider_registry.register(ProviderDefinition(
            provider_id="aura.github-static-staging",
            name="External GitHub Static Review", version="1.0.0",
            service_id=stage_service.service_id,
        ), stage_provider)
        kernel.capability_registry.register(CapabilityDefinition(
            capability_id=STAGE_CAPABILITY, name="Stage GitHub Source for Static Review",
            version="1.0.0", description="Inert source acquisition outside JAS",
            provider_id="aura.github-static-staging", provider_type=ProviderType.MCP,
            category=CapabilityCategory.SECURITY, tool_name=STAGE_TOOL,
            risk_level="medium", required_permissions=frozenset({STAGE_CAPABILITY}),
        ))
        # No global WRITE grant. Only this external workspace's staging
        # destination is authorized; every call still crosses MCPGateway.
        kernel.permission_engine.add_policy(
            local_staging_policy(evolution_workspace)
        )

    gateway = MCPGateway(
        capability_registry=kernel.capability_registry,
        provider_registry=kernel.provider_registry,
        permission_engine=kernel.permission_engine,
        approval_store=approval_store,
        approval_fingerprint_key=approval_fingerprint_key,
        event_bus=kernel.event_bus,
        audit_ledger=gateway_audit_ledger,
    )

    task_service = AgentTaskService(
        AgentExecutor(gateway=gateway, event_bus=kernel.event_bus),
        memory=task_memory,
        state_machine=task_state_machine,
        workflow_store=workflow_store,
        checkpoint_artifacts=checkpoint_artifacts,
    )

    app = create_composed_app(
        config=kernel_config.runtime,
        backend_config=kernel_config.backend,
        task_service=task_service,
        event_bus=kernel.event_bus,
        permission_engine=kernel.permission_engine,
        kernel=kernel,
        gateway=gateway,
        approval_store=approval_store,
        storage_mode=storage_mode,
    )

    if storage_mode is StorageMode.LOCAL:
        synthesis_provider = LocalSynthesisMCPProvider(
            inference_service=app.state.inference_service,
            model=kernel_config.runtime.model,
        )
        synthesis_service = ServiceDefinition(
            name="local_synthesis_mcp", version="1.0.0", provider="aura",
            category=ServiceCategory.MCP,
            capabilities=frozenset({SYNTH_CAPABILITY}),
            tags={"read-only", "inference-only"},
        )
        kernel.service_registry.register(synthesis_service, synthesis_provider)
        kernel.provider_registry.register(ProviderDefinition(
            provider_id="aura.local-synthesis", name="AURA Local Synthesis",
            version="1.0.0", service_id=synthesis_service.service_id,
        ), synthesis_provider)
        kernel.capability_registry.register(CapabilityDefinition(
            capability_id=SYNTH_CAPABILITY, name="Local Text Synthesis",
            version="1.0.0", description="Answer or summarize text using local inference",
            provider_id="aura.local-synthesis", provider_type=ProviderType.MCP,
            category=CapabilityCategory.LANGUAGE, tool_name=SYNTH_TOOL,
            risk_level="low", required_permissions=frozenset({SYNTH_CAPABILITY}),
        ))
        kernel.permission_engine.add_policy(PermissionPolicy(
            policy_id="local-owner:local-synthesis:inference",
            policy_version="1.0.0", principal_id="local_owner",
            capability_id=SYNTH_CAPABILITY, operation_id=SYNTH_CAPABILITY,
            resource_scope="local_default", authorization_level=AuthorizationLevel.READ,
            decision=AuthorizationDecision.ALLOW,
        ))

    app.state.self_discovery = None
    if self_discovery_enabled:
        discovery_db = os.getenv("AURA_SELF_DISCOVERY_DB", "").strip()
        if evolution_workspace is not None:
            discovery_db = str(evolution_workspace.root / "catalog" / "proposals.sqlite3")
        if not discovery_db:
            discovery_db = str(Path(os.getenv("LOCALAPPDATA", str(Path.home()))) /
                               "AURA" / "self-discovery.sqlite3")
        app.state.self_discovery = SelfDiscoveryEngine(
            gateway=gateway, db_path=discovery_db, principal_id="local_owner",
            interval_seconds=int(os.getenv("AURA_SELF_DISCOVERY_INTERVAL_SECONDS", "3600")),
            workspace=evolution_workspace, auto_stage=evolution_workspace is not None,
        )
    app.include_router(self_discovery_router)
    app.state.autonomous_activation = None
    if (storage_mode is StorageMode.LOCAL
            and evolution_workspace is not None
            and os.getenv("AURA_EVOLUTION_AUTO_ACTIVATE", "0").strip() == "1"):
        from aura_core.evolution.activation_runtime import DelegatedMCPActivationManager
        manager = DelegatedMCPActivationManager(
            workspace=evolution_workspace, kernel=kernel,
        )
        app.state.autonomous_activation = manager
        if app.state.self_discovery is not None:
            app.state.self_discovery.on_verified = manager.scan
    # Explicitly opt-in at runtime via authenticated Owner REST/assistant/HUD.
    app.state.continuous_evolution = None
    if (app.state.self_discovery is not None and evolution_workspace is not None
            and os.getenv("AURA_CONTINUOUS_EVOLUTION_ENABLED", "1").strip() == "1"):
        review = getattr(app.state, "evolution_review", None)
        analyzer = getattr(review, "analyzer", None)
        if analyzer is None:
            analyzer = getattr(getattr(review, "_delegate", None), "analyzer", None)
        app.state.continuous_evolution = ContinuousEvolutionController(
            discovery=app.state.self_discovery,
            activation=app.state.autonomous_activation,
            analyzer=analyzer,
            interval_seconds=int(os.getenv("AURA_CONTINUOUS_EVOLUTION_SECONDS", "240")),
        )
    app.state.feature_catalog = feature_catalog
    app.include_router(capability_center_router)
    app.state.http_bearer_token = http_bearer_token
    app.state.http_principal_id = http_principal_id
    app.state.approval_store = approval_store
    app.state.gateway_audit_ledger = gateway_audit_ledger
    # User-opted draft quarantine is DATA only, outside locked JAS sources.
    # Only the composition root can attach it to the Kernel EventBus.
    if os.getenv("AURA_EVOLUTION_DRAFTS_ENABLED", "0").strip() == "1":
        drafts_path = os.getenv("AURA_EVOLUTION_DRAFTS_PATH", "").strip()
        if not drafts_path:
            raise RuntimeError("Explicit private evolution draft path is required")
        app.state.evolution_review_gateway = EvolutionReviewGateway(
            directory=drafts_path,
            # The immutable checkout trust root is derived from installed
            # code, never from an operator override or model-controlled data.
            checkout_root=Path(__file__).resolve().parents[3],
            event_bus=kernel.event_bus,
        )
    app.state.graph_store = graph_store
    app.state.screen_control_enabled = screen_control_enabled
    app.state.screen_read_enabled = screen_read_enabled
    app.state.swarm_orchestrator = SwarmOrchestrator(gateway=gateway, event_bus=kernel.event_bus)
    app.state.storage_mode = storage_mode
    app.state.task_memory = task_memory
    app.state.checkpoint_artifacts = checkpoint_artifacts
    app.state.remote_object_storage = remote_objects
    # Imported skills are declarative proposals only; invocation still requires Gateway authorization.
    app.state.agent_skills_mcp_registry = AgentSkillsMCPRegistry()
    # Diagnostic only: no automatic microphone, model downloads or external calls.
    app.state.sherpa_onnx_config = SherpaOnnxConfig.from_env()

    # Optional *real* live SVG telemetry: no implicit PermissionEngine ALLOW.
    # Every browser read still requires HTTP bearer auth and exact Gateway policy.
    app.state.live_svg_chart = None
    app.state.live_svg_chart_provider = None
    if os.getenv("AURA_LIVE_CHART_ENABLED", "0").strip().casefold() in {"1", "true", "yes", "on"}:
        app.state.live_svg_chart_provider = register_live_svg_chart(
            services=kernel.service_registry,
            providers=kernel.provider_registry,
            capabilities=kernel.capability_registry,
            event_bus=kernel.event_bus,
        )
        app.state.live_svg_chart = GovernedLiveSVGChart(
            gateway, authenticated_principal_id=http_principal_id,
        )
        app.include_router(live_svg_chart_router)

    # Opt-in persisted live task states: HTTP bearer + per-read MCP authorization.
    app.state.live_task_panel = None
    app.state.live_task_panel_provider = None
    if os.getenv("AURA_LIVE_TASK_PANEL_ENABLED", "0").strip().casefold() in {"1", "true", "yes", "on"}:
        app.state.live_task_panel_provider = register_live_task_panel(
            services=kernel.service_registry,
            providers=kernel.provider_registry,
            capabilities=kernel.capability_registry,
            event_bus=kernel.event_bus,
            task_state_machine=task_state_machine,
        )
        app.state.live_task_panel = GovernedLiveTaskPanel(
            gateway, authenticated_principal_id=http_principal_id,
        )
        app.include_router(live_task_panel_router)

    # Real managed local applications: opt-in, pinned trusted manifest and
    # existing human-reviewed one-shot Gateway approval store. No auto policy.
    app.state.managed_applications = None
    app.state.managed_applications_provider = None
    if os.getenv("AURA_MANAGED_APPLICATIONS_ENABLED", "0").strip().casefold() in {"1", "true", "yes", "on"}:
        if http_bearer_token is None or approval_store is None:
            raise RuntimeError("Managed applications require HTTP Owner bearer and durable approval store")
        manifest_path = os.getenv("AURA_MANAGED_APPLICATIONS_MANIFEST", "")
        trusted_apps = load_managed_app_manifest(manifest_path)
        app.state.managed_applications_provider = register_managed_applications(
            services=kernel.service_registry,
            providers=kernel.provider_registry,
            capabilities=kernel.capability_registry,
            specifications=trusted_apps,
            event_bus=kernel.event_bus,
        )
        app.state.managed_applications = GovernedManagedApplications(
            gateway, authenticated_principal_id=http_principal_id,
        )
        app.include_router(managed_applications_router)

    # #27 strictly opt-in offline Docker terminal, no shell or implicit grants.
    # Windows requires separately attested Owner broker; configuration fails closed.
    app.state.governed_terminal = None
    app.state.terminal_provider = None
    app.state.terminal_command_ids = ()
    if os.getenv("AURA_DOCKER_TERMINAL_ENABLED", "0").strip().casefold() in {"1", "true", "yes", "on"}:
        if http_bearer_token is None or approval_store is None:
            raise RuntimeError("Terminal requires authenticated Owner and durable approval store")
        engine, fixed_commands = load_terminal_config(os.getenv("AURA_DOCKER_TERMINAL_CONFIG", ""))
        app.state.terminal_provider = register_docker_terminal(
            services=kernel.service_registry,
            providers=kernel.provider_registry,
            capabilities=kernel.capability_registry,
            event_bus=kernel.event_bus, engine=engine, commands=fixed_commands,
        )
        app.state.governed_terminal = GovernedDockerTerminal(
            gateway, principal_id=http_principal_id,
        )
        app.state.terminal_command_ids = tuple(command.command_id for command in fixed_commands)
        app.include_router(terminal_router)

    # #33 explicitly stepped persistent command DAG. No background execution.
    # Each action crosses BOTH its own Gateway scope and the #27 terminal
    # command's independently consumed one-shot human approval.
    app.state.command_sequence_provider = None
    app.state.governed_command_sequences = None
    if os.getenv("AURA_COMMAND_SEQUENCES_ENABLED", "0").strip().casefold() in {"1", "true", "yes", "on"}:
        if app.state.governed_terminal is None:
            raise RuntimeError("Command sequences require enabled governed Docker terminal")
        raw_sequence_key = os.getenv("AURA_COMMAND_SEQUENCE_HMAC_KEY", "")
        if len(raw_sequence_key) != 64 or not re.fullmatch("[0-9a-fA-F]{64}", raw_sequence_key):
            raise RuntimeError("Command sequences need an independent 32-byte Owner HMAC key")
        app.state.command_sequence_provider = register_command_sequences(
            services=kernel.service_registry, providers=kernel.provider_registry,
            capabilities=kernel.capability_registry, event_bus=kernel.event_bus,
            tasks=task_state_machine, terminal=app.state.governed_terminal,
            hmac_key=bytes.fromhex(raw_sequence_key),
            allowed_command_ids=app.state.terminal_command_ids,
        )
        app.state.governed_command_sequences = GovernedCommandSequences(
            gateway, principal_id=http_principal_id,
        )
        app.include_router(sequence_router)

    event_runtime = EventBusRuntime(
        kernel.event_bus,
        enabled=os.getenv("AURA_EVENT_RUNTIME_ENABLED", "1").strip().casefold()
        not in {"0", "false", "no", "off"},
        idle_seconds=float(os.getenv("AURA_EVENT_IDLE_SECONDS", "300")),
        poll_interval_seconds=float(os.getenv("AURA_EVENT_POLL_INTERVAL_SECONDS", "0.1")),
    )
    app.state.event_bus_runtime = event_runtime
    app.state.task_state_machine = task_state_machine
    app.state.workflow_store = workflow_store
    compose_jarvis_subsystems(
        app, kernel=kernel, gateway=gateway, tasks=task_state_machine,
        workflows=workflow_store, memory=task_memory,
        local=storage_mode is StorageMode.LOCAL, principal=http_principal_id,
        bearer_token=http_bearer_token, approval_store=approval_store,
    )
    app.state.task_service = task_service

    def _reflection_planner(failure: dict) -> dict:
        return {"action": "replan", "reason": "tool_execution_failed",
                "failed_tool": failure.get("tool_name"),
                "requires_new_gateway_authorization": True, "automatic_execution": False}

    reflection_service = ReflectionService(kernel.event_bus, task_state_machine, _reflection_planner)
    app.state.reflection_service = reflection_service
    app.state.last_reflection_plan = None

    def _capture_reflection_plan(event: KernelEvent) -> None:
        app.state.last_reflection_plan = dict(event.payload)

    app.state.reflection_plan_unsubscribe = kernel.event_bus.subscribe(
        "ReflectionPlanReady", _capture_reflection_plan
    )

    async def deliver_proactive_notification(*, principal_id: str, message: str) -> None:
        kernel.event_bus.publish(KernelEvent(
            event_type="ProactiveNotificationReady",
            source_component="aura.proactive_notifier",
            payload={"principal_id": principal_id, "message": message, "requires_user_attention": True},
        ))

    app.state.proactive_notifier = ProactiveNotifier(
        deliver=deliver_proactive_notification,
        budget_per_day=int(os.getenv("AURA_PROACTIVE_DAILY_BUDGET", "5")),
        quiet_start=time.fromisoformat(os.getenv("AURA_QUIET_HOURS_START", "22:00")),
        quiet_end=time.fromisoformat(os.getenv("AURA_QUIET_HOURS_END", "08:00")),
    )

    # Autonomous execution is opt-in and fails startup if its explicit operation
    # allow-list is missing or malformed. It never creates permission policies.
    autonomy = compose_governed_autonomy(kernel=kernel, task_service=task_service)
    app.state.governed_autonomous_loop = autonomy.loop if autonomy is not None else None
    app.state.autonomy_components = autonomy
    app.state.stage_c_controller = None
    if stage_c_enabled:
        if not (screen_control_enabled or stage_c_browser_enabled):
            raise RuntimeError("Stage C requires at least one explicitly enabled MCP adapter")
        state_path = os.getenv("AURA_STAGE_C_DB_PATH", "").strip()
        if not state_path or not os.path.isabs(state_path):
            raise RuntimeError("AURA_STAGE_C_DB_PATH must be an explicit absolute private path")
        operations = []
        if screen_control_enabled:
            operations.append(AllowedOperation(
                capability_id="ScreenControl", operation_id="ScreenControl",
                tool_name="screen_control", risk_level=RiskLevel.HIGH,
                allowed_argument_keys=frozenset({"action", "x", "y", "text", "key"}),
                max_attempts=1,
            ))
        if stage_c_browser_enabled:
            operations.append(AllowedOperation(
                capability_id="BrowserControl", operation_id="BrowserControl",
                tool_name="browser_action", risk_level=RiskLevel.HIGH,
                allowed_argument_keys=frozenset({"action", "url", "selector", "text"}),
                max_attempts=1,
            ))
        planner = CapabilityDrivenPlanner(
            completion_provider=OllamaJSONCompletionProvider(
                base_url=os.getenv("AURA_OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
                model=os.getenv("AURA_INFERENCE_MODEL", "qwen3"),
                timeout_seconds=30,
            ),
            operations=operations, max_steps=8, timeout_seconds=30,
        )
        app.state.stage_c_controller = StageCController(
            ledger=StageCLedger(__import__("pathlib").Path(state_path)),
            gateway=gateway, planner=planner, browser_sessions=browser_sessions,
        )

    vision_enabled = os.getenv("AURA_SCREEN_VISION_ENABLED", "0").strip().casefold() in {"1", "true", "yes", "on"}
    if vision_enabled:
        vision_principals = frozenset(
            item.strip() for item in os.getenv("AURA_VISION_PRINCIPALS", "local_owner").split(",")
            if item.strip()
        )
        app.state.controlled_vision_service = ControlledVisionService(
            capture=DesktopScreenCapture(),
            provider=OllamaVisionProvider(
                base_url=os.getenv("AURA_OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
                model=os.getenv("AURA_VISION_MODEL", "qwen3-vl"),
                timeout_seconds=float(os.getenv("AURA_VISION_TIMEOUT_SECONDS", "30")),
            ),
            consent=lambda principal_id: principal_id in vision_principals,
        )
    else:
        app.state.controlled_vision_service = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        research_provider = None
        kokoro_provider = None
        filesystem_provider = None
        event_coordinator = None
        activation_start_task = None
        initialized_stores = []

        # Explicit fail-closed operator mode; a missing or mismatched local
        # model must not advertise this startup as voice ready.
        await preload_local_chat_model(
            kernel_config.runtime, kernel_config.backend,
            os.getenv("AURA_LOCAL_CHAT_PRELOAD_SHA256", "").strip(),
        )

        async def close_store(store):
            close = getattr(store, "close", None)
            if close is None:
                return
            result = close()
            if hasattr(result, "__await__"):
                await result

        # Initialize durable adapters before serving requests. If any remote
        # store fails, startup aborts instead of falling back to local files.
        try:
            for store in startup_stores:
                await store.initialize()
                initialized_stores.append(store)
        except Exception:
            for store in reversed(initialized_stores):
                try:
                    await close_store(store)
                except Exception:
                    logger.exception("Persistence rollback failed")
            raise

        # MCP_HEALTH_REPORT_PATCH: report only after successful provider setup.
        def report_mcp_healthy(config):
            monitor = kernel.health_monitor
            registry = kernel.service_registry
            if monitor is None or registry is None:
                raise RuntimeError("Kernel health services are unavailable")

            record = next(
                (
                    item for item in registry.records()
                    if item.definition.provider == "mcp"
                    and item.definition.name == config.service_name
                    and item.definition.version == config.service_version
                ),
                None,
            )
            if record is None:
                raise RuntimeError(
                    f"MCP service registration not found: {config.service_name}"
                )

            registry.update_state(record.service_id, ServiceState.RUNNING)
            monitor.report(
                HealthReport(
                    service_id=record.service_id,
                    available=True,
                    ready=True,
                    live=True,
                )
            )

        event_bridge = getattr(
            _app.state,
            "event_bridge",
            None,
        )

        learning_scheduler = getattr(
            _app.state,
            "learning_scheduler",
            None,
        )

        # Diagnostic/API tests exercise the composed Kernel without spawning
        # external stdio processes. Production keeps providers enabled unless
        # this explicit test/deployment switch is set.
        if os.getenv("AURA_DISABLE_EXTERNAL_PROVIDERS", "0") == "1":
            local_evolution = getattr(_app.state, "evolution_review", None)
            try:
                # Review is independently opted-in and does not start MCP.
                if local_evolution is not None:
                    local_evolution.start()
                yield
            finally:
                if local_evolution is not None:
                    try:
                        await local_evolution.stop()
                    except Exception:
                        logger.exception("Local evolution review shutdown failed")
                reflection_service.close()
                app.state.reflection_plan_unsubscribe()
                for store in reversed(startup_stores):
                    try:
                        await close_store(store)
                    except Exception:
                        logger.exception("Persistence shutdown failed")
                if not startup_stores:
                    for store in (approval_store, workflow_store, task_state_machine, task_memory):
                        if store is not None:
                            try:
                                await close_store(store)
                            except Exception:
                                logger.exception("Local persistence shutdown failed")
            return

        try:
            logger.info(
                "LIFESPAN: registering research MCP"
            )

            research_provider = await register_research_mcp(
                config=research_config,
                services=kernel.service_registry,
                providers=kernel.provider_registry,
                capabilities=kernel.capability_registry,
                tools=research_tools,
            )
            report_mcp_healthy(research_config)

            # Speech is optional; a broken local model/SDK handshake must
            # not take down tasks, STT, research or the HTTP control plane.
            app.state.tts_startup_available = False
            try:
                kokoro_provider = await register_kokoro_mcp(
                    config=kokoro_config,
                    services=kernel.service_registry,
                    providers=kernel.provider_registry,
                    capabilities=kernel.capability_registry,
                    tools=tts_tools,
                )
            except Exception:
                logger.exception("Local TTS startup failed; continuing with TTS degraded")
            else:
                report_mcp_healthy(kokoro_config)
                app.state.tts_startup_available = True

            filesystem_provider = await register_local_filesystem_mcp(
                config=filesystem_config,
                services=kernel.service_registry,
                providers=kernel.provider_registry,
                capabilities=kernel.capability_registry,
                tools=filesystem_tools,
            )
            report_mcp_healthy(filesystem_config)
            # File reads are still dispatched through MCPGateway and Permission Engine.
            # Registration alone is not permission to execute the tool.

            # TTS always crosses MCPGateway + Permission Engine; the provider
            # connection itself is not an authorization grant.
            app.state.speech_synthesizer = GatewaySpeechSynthesizer(
                gateway=gateway, principal_id=os.getenv("AURA_SPEECH_PRINCIPAL", "local_owner"),
                capability_id=kokoro_config.capability_id,
                operation_id=kokoro_config.operation_id,
                tool_name=kokoro_config.tool_name,
                resource_scope=os.getenv("AURA_SPEECH_RESOURCE_SCOPE", "local_default"),
            )
            sherpa_health = app.state.sherpa_onnx_config.health()
            recognizer = (
                SherpaOnnxRecognizer(app.state.sherpa_onnx_config)
                if sherpa_health["available"] else shared_whisper_recognizer()
            )
            app.state.speech_session_manager = FullDuplexSessionManager(
                recognizer=recognizer,
                synthesizer=app.state.speech_synthesizer,
                player=EventBusAudioPlayer(kernel.event_bus),
                event_bus=kernel.event_bus,
            )

            # Discover metadata from providers only after their live MCP
            # connections and registries are established. Discovery creates
            # proposals; it never auto-approves or grants execution policy.
            discovery = DynamicCapabilityDiscovery(kernel.capability_registry)
            _app.state.capability_discovery = discovery
            for provider_record in kernel.provider_registry.records():
                try:
                    connected_provider = kernel.provider_registry.resolve(
                        provider_record.definition.provider_id
                    )
                    if not isinstance(connected_provider, MCPProvider) or not connected_provider.is_connected:
                        continue
                    discovered_tools = await connected_provider.list_tools()
                    category = "voice" if "tts" in provider_record.definition.provider_id.casefold() or "kokoro" in provider_record.definition.provider_id.casefold() else "research"
                    discovery.discover_mcp_tools(
                        provider_record.definition.provider_id,
                        [
                            {
                                "name": tool.name,
                                "description": tool.description or "",
                                "inputSchema": tool.input_schema,
                            }
                            for tool in discovered_tools
                        ],
                        category=category,
                    )
                    logger.info(
                        "MCP capability proposals discovered",
                        extra={
                            "provider_id": provider_record.definition.provider_id,
                            "tool_count": len(discovered_tools),
                        },
                    )
                except Exception:
                    logger.warning(
                        "MCP capability discovery failed; provider remains governed by existing registrations",
                        extra={"provider_id": provider_record.definition.provider_id},
                        exc_info=True,
                    )

            # The deterministic planner emits public-web; grants must match
            # that scope exactly, never broaden to arbitrary local resources.
            install_local_research_policies(
                kernel.permission_engine,
                research_config,
            )
            kernel.permission_engine.add_policy(
                PermissionPolicy(
                    policy_id="local-user:speech.synthesize:local_default",
                    policy_version="1.0.0",
                    principal_id="local_owner",
                    capability_id="speech.synthesize",
                    operation_id="speech.synthesize",
                    resource_scope="local_default",
                    authorization_level=AuthorizationLevel.EXECUTE,
                    decision=AuthorizationDecision.ALLOW,
                )
            )

            # Local filesystem reads are limited to the registered test-data capability.
            # MCPGateway still enforces this policy before any provider tool invocation.
            kernel.permission_engine.add_policy(
                PermissionPolicy(
                    policy_id="local-owner:filesystem.read_test_data:test-data",
                    policy_version="1.0.0",
                    principal_id="local_owner",
                    capability_id="filesystem.read_test_data",
                    operation_id="filesystem.read_test_data",
                    resource_scope="local_default",
                    authorization_level=AuthorizationLevel.READ,
                    decision=AuthorizationDecision.ALLOW,
                )
            )

            logger.info(
                "LIFESPAN: starting kernel"
            )

            await asyncio.wait_for(
                asyncio.to_thread(
                    kernel.start
                ),
                timeout=15.0,
            )

            logger.info(
                "LIFESPAN: kernel started"
            )

            if event_bridge is not None:
                logger.info(
                    "LIFESPAN: starting event bridge"
                )

                await asyncio.wait_for(
                    event_bridge.start(),
                    timeout=10.0,
                )

            if learning_scheduler is not None:
                logger.info(
                    "LIFESPAN: starting learning scheduler"
                )

                await asyncio.wait_for(
                    learning_scheduler.start(),
                    timeout=10.0,
                )

            # The runtime owns the sole EventBus dispatch loop. Start it only
            # after the Kernel and existing event bridge are ready.
            event_runtime.start()
            delegated_activation = getattr(_app.state, "autonomous_activation", None)
            if delegated_activation is not None:
                # No independent MCP handshake is allowed to block /health.
                # start() schedules the signed-evidence scan inside its daemon.
                activation_start_task = asyncio.create_task(
                    delegated_activation.start(), name="aura-activation-startup",
                )
            discovery_worker = getattr(_app.state, "self_discovery", None)
            if (discovery_worker is not None
                    and getattr(_app.state, "continuous_evolution", None) is None):
                # Legacy review-only scheduler is superseded by explicit
                # continuous start/stop when that controller is configured.
                discovery_worker.start()

            # The outer composition replaces create_api lifespan. Start the
            # existing review-only local memory reflection here.
            local_reflection = getattr(_app.state, "background_thinking", None)
            if local_reflection is not None:
                local_reflection.start()

            # This composition replaces create_api's lifespan. Preserve the
            # explicitly opted-in, review-only evolution worker as well.
            local_evolution = getattr(_app.state, "evolution_review", None)
            if local_evolution is not None:
                local_evolution.start()

            # Reflection integration is conditional: it is activated only if
            # the composition root explicitly provides the existing daemon.
            reflection_daemon = getattr(
                _app.state, "idle_memory_reflection_daemon", None
            )
            if reflection_daemon is not None and os.getenv(
                "AURA_EVENT_REFLECTION_ENABLED", "0"
            ).strip().casefold() in {"1", "true", "yes", "on"}:
                event_coordinator = EventDrivenOrchestrationCoordinator(
                    event_bus=kernel.event_bus,
                    reflection_daemon=reflection_daemon,
                    enabled=True,
                    cooldown_seconds=float(
                        os.getenv("AURA_EVENT_REFLECTION_COOLDOWN_SECONDS", "300")
                    ),
                )
                event_coordinator.start()
                _app.state.event_driven_orchestration = event_coordinator

            logger.info(
                "AURA LIFESPAN STARTUP COMPLETE"
            )

            yield

        except asyncio.CancelledError:
            logger.warning(
                "AURA lifespan startup cancelled"
            )
            raise

        except Exception:
            logger.exception(
                "AURA lifespan startup failed"
            )
            raise

        finally:
            logger.info(
                "AURA LIFESPAN SHUTDOWN BEGIN"
            )

            reflection_service.close()
            app.state.reflection_plan_unsubscribe()

            if event_coordinator is not None:
                try:
                    event_coordinator.stop()
                except Exception:
                    logger.exception("Event-driven orchestration unsubscribe failed")

            continuous_worker = getattr(app.state, "continuous_evolution", None)
            if continuous_worker is not None:
                try:
                    await continuous_worker.stop()
                except Exception:
                    logger.exception("Continuous Evolution shutdown failed")
            discovery_worker = getattr(app.state, "self_discovery", None)
            if discovery_worker is not None:
                try:
                    await discovery_worker.stop()
                except Exception:
                    logger.exception("Self-discovery shutdown failed")

            if activation_start_task is not None:
                # Prevent late task startup after shutdown has begun.
                if not activation_start_task.done():
                    activation_start_task.cancel()
                try:
                    await activation_start_task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    logger.exception("Asynchronous delegated activation startup failed")
            delegated_activation = getattr(app.state, "autonomous_activation", None)
            if delegated_activation is not None:
                try:
                    await delegated_activation.close()
                except Exception:
                    logger.exception("Delegated MCP shutdown failed")

            local_evolution = getattr(app.state, "evolution_review", None)
            if local_evolution is not None:
                try:
                    await local_evolution.stop()
                except Exception:
                    logger.exception("Local evolution review shutdown failed")

            local_reflection = getattr(app.state, "background_thinking", None)
            if local_reflection is not None:
                try:
                    await local_reflection.stop()
                except Exception:
                    logger.exception("Local reflection shutdown failed")

            try:
                await event_runtime.stop(timeout_seconds=5.0)
            except Exception:
                logger.exception("EventBus runtime shutdown failed")

            if learning_scheduler is not None:
                try:
                    await asyncio.wait_for(
                        learning_scheduler.stop(),
                        timeout=15.0,
                    )
                except Exception:
                    logger.exception(
                        "Learning scheduler shutdown failed"
                    )

            if event_bridge is not None:
                try:
                    await asyncio.wait_for(
                        event_bridge.stop(),
                        timeout=10.0,
                    )
                except Exception:
                    logger.exception(
                        "Event bridge shutdown failed"
                    )

            if kernel.state.value == "running":
                try:
                    await asyncio.wait_for(
                        asyncio.to_thread(
                            kernel.stop
                        ),
                        timeout=10.0,
                    )
                except Exception:
                    logger.exception(
                        "Kernel shutdown failed"
                    )

            if research_provider is not None:
                try:
                    # MCP stdio owns AnyIO cancellation scopes; wrapping its
                    # close in asyncio.wait_for exits that scope from a second
                    # cancellation context under TestClient shutdown.
                    await research_provider.close()
                except Exception:
                    logger.exception(
                        "Research provider shutdown failed"
                    )

            if kokoro_provider is not None:
                try:
                    await kokoro_provider.close()
                except Exception:
                    logger.exception("Kokoro provider shutdown failed")

            if filesystem_provider is not None:
                try:
                    await filesystem_provider.close()
                except Exception:
                    logger.exception("Local filesystem provider shutdown failed")

            if startup_stores:
                for store in reversed(startup_stores):
                    try:
                        await close_store(store)
                    except Exception:
                        logger.exception("Persistence shutdown failed")
            else:
                for store in (approval_store, workflow_store, task_state_machine, task_memory):
                    if store is not None:
                        try:
                            await close_store(store)
                        except Exception:
                            logger.exception("Local persistence shutdown failed")

            chart_provider = getattr(app.state, "live_svg_chart_provider", None)
            if chart_provider is not None:
                chart_provider.close()
            task_panel_provider = getattr(app.state, "live_task_panel_provider", None)
            if task_panel_provider is not None:
                task_panel_provider.close()
            managed_apps_provider = getattr(app.state, "managed_applications_provider", None)
            if managed_apps_provider is not None:
                managed_apps_provider.close()
            logger.info(
                "AURA LIFESPAN SHUTDOWN COMPLETE"
            )

    _app_lifespan = lifespan
    app.router.lifespan_context = _app_lifespan

    return app


app = build_app()
