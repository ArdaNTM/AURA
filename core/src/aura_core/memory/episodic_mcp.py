"""Opt-in, Gateway-scoped SQLite episodic-memory MCP provider (#1/#99).

This adds no permission policy, Owner identity, network endpoint or self-activation.
Recalled text is *untrusted data*, not an instruction or a source of tool grants.
"""
from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime
from typing import Any, Callable

from aura_core.application.episodic_memory import EpisodicMemoryStore
from aura_core.kernel.capabilities import (
    CapabilityCategory, CapabilityDefinition, ProviderType,
)
from aura_core.kernel.services import ServiceCategory, ServiceDefinition
from aura_core.mcp.dispatch_context import current_dispatch
from aura_core.mcp.mcp_provider import MCPTool
from aura_core.mcp.provider import ProviderDefinition

CAPABILITIES = {
    "remember": "aura.memory.episodic.write",
    "recall": "aura.memory.episodic.read",
    "forget": "aura.memory.episodic.delete",
}
KINDS = ["preference", "fact", "episode", "goal", "lesson", "reasoning"]
HUB_CATEGORIES = ("personal", "research", "document")
TASK_HISTORY_CAPABILITY = "aura.memory.task-history.read"
_TASK_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z", re.ASCII)


class ScopedEpisodicMemoryMCP:
    provider_id = "aura.scoped-episodic-memory"
    requires_approval = False  # The high-risk delete tool independently requires it.

    def __init__(self, store: EpisodicMemoryStore, *,
                 task_memory: Callable[[], Any] | None = None) -> None:
        if not isinstance(store, EpisodicMemoryStore):
            raise TypeError("Existing durable EpisodicMemoryStore is required")
        self.store = store
        self._task_memory = task_memory

    async def list_tools(self) -> tuple[MCPTool, ...]:
        tools = (
            MCPTool(
                "remember", "Persist bounded user-provided data scoped to current principal",
                {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string", "enum": KINDS},
                        "content": {"type": "string", "minLength": 1, "maxLength": 8000},
                        "hub_category": {"type": "string", "enum": list(HUB_CATEGORIES)},
                    },
                    "required": ["kind", "content"],
                    "additionalProperties": False,
                },
            ),
            MCPTool(
                "recall", "Read only current principal's untrusted durable memory",
                {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "maxLength": 200},
                        "limit": {"type": "integer"},
                        "hub_category": {"type": "string", "enum": list(HUB_CATEGORIES)},
                    },
                    "additionalProperties": False,
                },
            ),
            MCPTool(
                "forget", "Single-use approval-bound delete of scoped memory",
                {
                    "type": "object",
                    "properties": {
                        "memory_id": {"type": "string", "minLength": 1, "maxLength": 128},
                    },
                    "required": ["memory_id"],
                    "additionalProperties": False,
                },
            ),
        )

        if self._task_memory is None:
            return tools
        return (*tools, MCPTool("task_history", "Read bounded task lifecycle memory for the current principal",
                               {"type": "object", "properties": {"task_id": {"type": "string", "maxLength": 128}},
                                "required": ["task_id"], "additionalProperties": False}))

    async def call_tool(self, name: str, arguments: Any = None) -> dict[str, Any]:
        grant = current_dispatch()
        expected = TASK_HISTORY_CAPABILITY if name == "task_history" and self._task_memory is not None else CAPABILITIES.get(name)
        if (
            grant is None
            or expected is None
            or grant.capability_id != expected
            or grant.tool_name != name
            or not isinstance(grant.principal_id, str)
            or not grant.principal_id.strip()
        ):
            raise PermissionError("Memory requires exact MCP Gateway dispatch grant")
        if name == "forget" and (
            grant.risk_level not in {"high", "critical"} or
            not grant.approval_consumed
        ):
            raise PermissionError("Memory deletion requires consumed high-risk approval")
        if name != "forget" and grant.risk_level not in {"low", "medium", "high", "critical"}:
            raise PermissionError("Invalid memory tool risk level")
        args = arguments if isinstance(arguments, dict) else {}
        tools = {item.name: item.input_schema for item in await self.list_tools()}
        # Defence in depth for accidental direct dispatch from other adapters.
        from aura_core.mcp.gateway import _validate_json_schema
        _validate_json_schema(args, tools[name])
        principal_id = grant.principal_id

        if name == "task_history":
            if not _TASK_KEY.fullmatch(args["task_id"]):
                raise ValueError("Invalid task reference")
            coordinator = self._task_memory()
            from aura_core.application.task_memory import TaskMemoryCoordinator
            if not isinstance(coordinator, TaskMemoryCoordinator):
                raise RuntimeError("Local task memory is unavailable")
            records = await asyncio.to_thread(coordinator.store.recall,
                principal_id=principal_id, task_id=args["task_id"], limit=20)
            if any(row.principal_id != principal_id or row.task_id != args["task_id"] for row in records):
                raise RuntimeError("Task history scope check failed")
            return {"task_id": args["task_id"], "records": [
                {"content": row.content[:800], "created_at": datetime.fromtimestamp(row.created_at, UTC).isoformat(), "untrusted": True}
                for row in records if row.source == "task_lifecycle"
            ]}

        if name == "remember":
            record = await asyncio.to_thread(
                self.store.remember,
                principal_id=principal_id, kind=args["kind"], content=args["content"],
                tags=("hub:" + args["hub_category"],) if "hub_category" in args else (),
            )
            return {**record.to_dict(), "untrusted": True}
        if name == "recall":
            category = args.get("hub_category")
            limit = max(1, min(args.get("limit", 20), 100))
            records = await asyncio.to_thread(
                self.store.recall,
                principal_id=principal_id,
                query=args.get("query", ""),
                kind="fact" if category == "personal" else "episode" if category is not None else None,
                limit=100 if category is not None else limit,
            )
            # Fixed bounded window through the existing owner-scoped store; no
            # second database or unscoped SQL query for the knowledge view.
            hits = [record for record in records if category is None or ("hub:" + category) in record.tags]
            return {"records": [
                {**record.to_dict(), "untrusted": True}
                for record in hits[:limit]
            ], **({"bounded": len(records) == 100 or len(hits) > limit} if category is not None else {})}
        deleted = await asyncio.to_thread(
            self.store.forget, principal_id=principal_id,
            memory_id=args["memory_id"],
        )
        return {"deleted": deleted}


def register_scoped_memory(kernel: Any, provider: ScopedEpisodicMemoryMCP) -> None:
    """Explicit registration only; local policies remain default-DENY.

    Must be called by a separately reviewed bootstrap. Deliberately does not
    mutate main.py or initialize an implicit listening network endpoint.
    """
    if (
        kernel.service_registry is None or
        kernel.provider_registry is None or
        kernel.capability_registry is None
    ):
        raise RuntimeError("AURA Kernel must be bootstrapped first")
    registered = dict(CAPABILITIES)
    if provider._task_memory is not None:
        registered["task_history"] = TASK_HISTORY_CAPABILITY
    service = ServiceDefinition(
        name="scoped_episodic_memory_mcp", version="1.0.0", provider="aura",
        category=ServiceCategory.MCP,
        capabilities=frozenset(registered.values()),
        tags=frozenset({"memory", "sqlite", "mcp", "gateway-scoped"}),
    )
    kernel.service_registry.register(service, provider)
    kernel.provider_registry.register(ProviderDefinition(
        provider_id=provider.provider_id,
        name="Scoped SQLite Episodic Memory",
        version="1.0.0", service_id=service.service_id,
        description="Durable memory, fully governed by existing MCP Gateway",
    ), provider)
    for name, capability_id in registered.items():
        kernel.capability_registry.register(CapabilityDefinition(
            capability_id=capability_id,
            name=f"Scoped memory {name}",
            version="1.0.0",
            description="Principal-scoped, untrusted episodic memory data",
            provider_id=provider.provider_id, provider_type=ProviderType.MCP,
            category=CapabilityCategory.MEMORY,
            tool_name=name,
            risk_level="high" if name == "forget" else "medium" if name == "task_history" else "low",
            required_permissions=frozenset({capability_id}),
        ))
