"""Conservative chat routing; existing task engines are selected before model prose."""
from __future__ import annotations

from dataclasses import dataclass
import re
from urllib.parse import urlsplit


@dataclass(frozen=True, slots=True)
class ChatRoute:
    model: str
    reason: str


_GEMMA = re.compile(r"(?:ollama/)?gemma[0-9.]*:[a-z0-9][a-z0-9._-]{0,80}\Z", re.I)


def choose_chat_model(
    *, configured_model: str, runtime: str, endpoint: str,
    qualified_gemma: str | None, constrained: bool,
    has_history: bool, has_research: bool, has_task_record: bool,
) -> ChatRoute:
    """Prefer a separately opted-in local Gemma only for uncomplicated prose."""
    default = ChatRoute(configured_model, "configured_provider")
    if (runtime.casefold() != "ollama" or not qualified_gemma
            or not _GEMMA.fullmatch(qualified_gemma) or constrained
            or has_history or has_research or has_task_record):
        return default
    try:
        target = urlsplit(endpoint)
        port = target.port
    except ValueError:
        return default
    if (target.scheme != "http" or target.hostname not in {"127.0.0.1", "::1", "localhost"}
            or target.username is not None or target.password is not None
            or target.path not in ("", "/") or target.query or target.fragment or port is None):
        return default
    return ChatRoute(qualified_gemma.removeprefix("ollama/"), "opt_in_local_simple_prose")
