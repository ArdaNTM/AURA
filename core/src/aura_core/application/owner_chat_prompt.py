"""Pure stable Owner chat presentation prefix; no authority or user state."""
from __future__ import annotations

from aura_core.application.context_synthesizer import public_conversation_system_prompt
from aura_core.application.persona_policy import PersonaPolicy


def owner_chat_system_prefix(base_prompt: str, persona: PersonaPolicy) -> str:
    return base_prompt + "\n\n" + persona.system_style_prompt()


def public_default_owner_chat_system_prefix() -> str:
    # Only public constants. No preferences, registries, request context, or
    # authorization may flow into the optional prefill request.
    return owner_chat_system_prefix(public_conversation_system_prompt(), PersonaPolicy())
