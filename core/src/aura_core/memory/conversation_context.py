"""Combine independent, scoped conversation-memory sources without model authority."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from itertools import islice


logger = logging.getLogger(__name__)
_VECTOR_TIMEOUT_SECONDS = 1.0
_ITEMS_PER_SOURCE = 5
_CHARS_PER_ITEM = 800


def _merge_records(
    episodic: Iterable[str], vector: Iterable[str],
) -> tuple[str, ...]:
    """Protect the first-party share of the prompt and discard exact duplicates."""
    result: list[str] = []
    seen: set[str] = set()
    for source in (episodic, vector):
        for value in islice(source, _ITEMS_PER_SOURCE):
            if type(value) is not str:
                continue
            # Keep each record intact as one line; a multiline record should
            # not take multiple slots or create fake prompt section boundaries.
            clean = " ".join(value[:4000].split())[:_CHARS_PER_ITEM].strip()
            key = clean.casefold()
            if key and key not in seen:
                seen.add(key)
                result.append(clean)
    return tuple(result)


async def _read_source(
    name: str,
    read: Callable[[], Awaitable[Iterable[str]]],
    *,
    request_id: str,
    timeout: float | None = None,
) -> Iterable[str]:
    try:
        if timeout is None:
            return await read()
        # Admission time counts. Cancelling this await must not leave a vector
        # request running alongside subsequent inference.
        async with asyncio.timeout(timeout):
            return await read()
    except Exception as exc:
        # Adapter exceptions may contain memory text or endpoint configuration.
        # Log only the source and exception type.
        logger.warning(
            "Conversation memory source unavailable: %s (%s)",
            name,
            type(exc).__name__,
            extra={"request_id": request_id},
        )
        return ()


async def collect_conversation_memory(
    *,
    episodic_read: Callable[[], Awaitable[Iterable[str]]],
    vector_read: Callable[[], Awaitable[Iterable[str]]] | None,
    request_id: str,
) -> tuple[str, ...]:
    """Read the first-party store even when optional embeddings fail or time out."""
    if vector_read is None:
        return _merge_records(
            await _read_source("episodic", episodic_read, request_id=request_id),
            (),
        )
    episodic, vector = await asyncio.gather(
        _read_source("episodic", episodic_read, request_id=request_id),
        _read_source(
            "vector", vector_read, timeout=_VECTOR_TIMEOUT_SECONDS, request_id=request_id,
        ),
    )
    return _merge_records(episodic, vector)
