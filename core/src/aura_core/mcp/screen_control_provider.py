"""Approval-only ScreenControl MCP provider with injected desktop drivers."""
from __future__ import annotations

from typing import Any
from aura_core.mcp.dispatch_context import current_dispatch
from aura_core.mcp.mcp_provider import MCPTool


_ACTION_FIELDS = {
    "observe": {"action"},
    "click": {"action", "x", "y"},
    "type": {"action", "text"},
    "key": {"action", "key"},
}
_KEY_NAMES = frozenset({"enter", "tab", "escape", "backspace", "space", "up", "down", "left", "right"})


def validate_screen_action(args: object) -> str:
    """One exact bounded action; unrelated fields never influence dispatch."""
    if not isinstance(args, dict) or not isinstance(action := args.get("action"), str):
        raise ValueError("An exact GUI action is required")
    if _ACTION_FIELDS.get(action) != set(args):
        raise ValueError("Unexpected or missing GUI arguments")
    if action == "click" and not all(type(args[key]) is int and 0 <= args[key] <= 10000 for key in ("x", "y")):
        raise ValueError("Invalid screen coordinates")
    if action == "type":
        text = args["text"]
        if (not isinstance(text, str) or not 1 <= len(text) <= 1000
                or any(not char.isprintable() for char in text)):
            raise ValueError("Text must contain 1..1000 printable characters")
    if action == "key" and (not isinstance(args["key"], str) or args["key"] not in _KEY_NAMES):
        raise ValueError("Key not in the bounded allowlist")
    return action


class ScreenControlMCPProvider:
    provider_id = "aura.screen-control"
    requires_approval = True

    def __init__(self, *, vision: Any = None, input_driver: Any = None):
        # No implicit desktop driver: deployment must explicitly inject and
        # configure an environment-specific adapter.
        self.vision = vision
        self.input_driver = input_driver

    async def list_tools(self):
        return (MCPTool("screen_control", "Observe pixels or execute one approved GUI action",
            {"type": "object", "properties": {
                "action": {"type": "string", "enum": ["observe", "click", "type", "key"]},
                "x": {"type": "integer"}, "y": {"type": "integer"},
                "text": {"type": "string", "maxLength": 1000},
                "key": {"type": "string", "maxLength": 50}},
             "required": ["action"], "additionalProperties": False}),)

    async def call_tool(self, name, arguments=None):
        grant = current_dispatch()
        if (grant is None or name != "screen_control" or
                grant.tool_name != name or grant.capability_id != "ScreenControl" or
                not grant.approval_consumed or grant.risk_level not in {"high", "critical"}):
            raise PermissionError("ScreenControl requires consumed interactive Gateway approval")
        args = arguments
        action = validate_screen_action(args)
        if action == "observe":
            if self.vision is None:
                raise RuntimeError("Screen vision adapter not configured")
            image = await self.vision.capture()
            return {"description": await self.vision.describe(image, prompt="Describe the current screen"),
                    "untrusted": True}
        if self.input_driver is None:
            raise RuntimeError("Screen input driver not configured")
        if action == "click":
            await self.input_driver.click(args["x"], args["y"])
        elif action == "type":
            await self.input_driver.type_text(args["text"])
        else:
            await self.input_driver.press_key(args["key"])
        return {"executed": True, "action": action}
