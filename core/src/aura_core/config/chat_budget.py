"""Opt-in bounded local inference profile for the isolated A1 candidate."""
from __future__ import annotations

from dataclasses import dataclass
import os

from aura_core.contracts.messages import InferenceRequest


class ChatBudgetExceeded(ValueError):
    """The request cannot fit without discarding trusted input or constraints."""


@dataclass(frozen=True, slots=True)
class ChatBudget:
    context_tokens: int = 4096
    default_output_tokens: int = 640
    maximum_output_tokens: int = 1024
    protocol_reserve: int = 320
    deadline_seconds: float = 65.0
    keep_alive: str = "2m"

    @classmethod
    def from_environment(cls) -> ChatBudget | None:
        profile = os.environ.get("AURA_CHAT_BUDGET_PROFILE", "").strip()
        if not profile:
            return None
        if profile != "a1-candidate":
            raise ValueError("Unknown local chat budget profile")
        return cls()

    def output_tokens(self, request: InferenceRequest) -> int:
        output = request.max_tokens if request.max_tokens is not None else self.default_output_tokens
        if not 1 <= output <= self.maximum_output_tokens:
            raise ChatBudgetExceeded("The requested output exceeds the local model budget")
        # A conservative input byte budget, not an exact tokenizer count.
        # Reject rather than discard turns, evidence or requested constraints.
        size = sum(len(message.content.encode("utf-8")) + len(message.role) + 32 for message in request.messages)
        if size > self.context_tokens - self.protocol_reserve - output:
            raise ChatBudgetExceeded("The input exceeds the local context budget; shorten it or use a larger authorized profile")
        return output
