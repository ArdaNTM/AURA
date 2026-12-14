"""Private MCP adapter for a pinned, non-generative product detector."""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json

from aura_core.application.product_frame import PRODUCT_FRAME_OBSERVATION_PROMPT
from aura_core.mcp.dispatch_context import current_dispatch
from aura_core.mcp.mcp_provider import MCPTool
from aura_core.providers.ollama_vision_mcp import (
    PRODUCT_DETECTOR_PROVIDER, ImageUnderstandingDenied, ImageUnderstandingUnavailable,
    _CAPABILITY, _TOOL, _register_local_vision,
)


PRODUCT_DETECTOR_PRINCIPAL = "paired_device_product_vision"
_MAX_IMAGE = 2 * 1024 * 1024
_MAX_BASE64 = ((_MAX_IMAGE + 2) // 3) * 4


class ProductDetectorMCP:
    def __init__(self, detector):
        self._detector = detector

    async def verify_installed(self):
        # The fixed graph is digest-verified from the same bytes used at startup.
        return None

    async def list_tools(self):
        return (MCPTool(
            name=_TOOL, description="Label supported objects in one submitted local product photo",
            input_schema={
                "type": "object",
                "properties": {
                    "image_base64": {"type": "string", "minLength": 20, "maxLength": _MAX_BASE64},
                    "prompt": {"type": "string", "const": PRODUCT_FRAME_OBSERVATION_PROMPT},
                },
                "required": ["image_base64", "prompt"],
                "additionalProperties": False,
            },
        ),)

    async def call_tool(self, name, arguments=None):
        grant = current_dispatch()
        if (grant is None or grant.principal_id != PRODUCT_DETECTOR_PRINCIPAL
                or grant.capability_id != _CAPABILITY
                or grant.tool_name != _TOOL or name != _TOOL or grant.risk_level != "medium"):
            raise ImageUnderstandingDenied("AURA MCP Gateway dispatch is mandatory")
        if (not isinstance(arguments, dict) or set(arguments) != {"image_base64", "prompt"}
                or arguments["prompt"] != PRODUCT_FRAME_OBSERVATION_PROMPT):
            raise ValueError("Expected fixed consented photo request")
        encoded = arguments["image_base64"]
        if not isinstance(encoded, str) or not 20 <= len(encoded) <= _MAX_BASE64:
            raise ValueError("Expected bounded photo")
        try:
            image = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise ValueError("Invalid photo encoding") from exc
        if not 57 <= len(image) <= _MAX_IMAGE or not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Expected bounded PNG photo")
        try:
            description = await asyncio.get_running_loop().run_in_executor(None, self._detector.detect, image)
        except (OSError, ValueError, RuntimeError) as exc:
            raise ImageUnderstandingUnavailable("Local product detector failed") from exc
        if not isinstance(description, str) or not 1 <= len(description.encode("utf-8")) <= 1200:
            raise ImageUnderstandingUnavailable("Invalid local product label")
        return {
            "description": json.dumps({"status": "observed", "description": description}, ensure_ascii=False),
            "image_sha256": hashlib.sha256(image).hexdigest(),
            "trust": "UNTRUSTED_LOCAL_MODEL_OUTPUT",
        }


def register_product_detector(services, providers, capabilities, detector):
    instance = ProductDetectorMCP(detector)
    _register_local_vision(services, providers, capabilities, instance,
                           provider_id=PRODUCT_DETECTOR_PROVIDER, name="Local CPU product detector",
                           service_name="aura-local-product-detector")
    return instance
