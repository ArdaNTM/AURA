"""Pack prior chat as reference data and retain explicit multi-turn bindings."""
from __future__ import annotations

import json
import re
from typing import Iterable, Protocol

from aura_core.application.chat_dates import parse_explicit_date


_QUOTED = re.compile(r'```[\s\S]*?```|`[^`\n]*`|"(?:[^"\\]|\\.)*"|“[^”]*”')
_BINDING = re.compile(
    r"(?P<label>muhatap|alıcı|nesne|tarih|tercih)\s*:\s*(?P<value>[^;\n]{1,160})\s*\Z", re.I
)
_CORRECTION = re.compile(r"^(?:düzeltme|güncelleme|düzelt)\s*:\s*", re.I)
_KEY = {"muhatap": "recipient", "alıcı": "recipient", "nesne": "object", "tarih": "date", "tercih": "preference"}


class HistoryEntry(Protocol):
    role: str
    content: str


def _bindings(text: str):
    body = _QUOTED.sub(" ", text)
    for part in re.split(r"[;\n]+", body):
        clean = part.strip()
        corrected = bool(_CORRECTION.match(clean))
        match = _BINDING.fullmatch(_CORRECTION.sub("", clean))
        if not match:
            continue
        key = _KEY[match["label"].lower().replace("i\u0307", "i")]
        value = match["value"].strip()
        if not value or any(ord(char) < 32 or ord(char) == 127 for char in value):
            continue
        if key == "date":
            parsed = parse_explicit_date(value)
            if parsed is None:
                continue
            value = parsed.isoformat()
        yield key, value, corrected


def build_turn_context(history: Iterable[HistoryEntry], current: str) -> str:
    turns = list(history)[-8:]
    if not turns:
        return ""
    records = []
    remaining = 12000
    for turn in reversed(turns):
        if turn.role not in {"user", "assistant"} or remaining <= 0:
            continue
        clean = turn.content[:min(remaining, 3000)]
        if clean:
            records.append({"speaker": turn.role, "quoted_turn": clean})
            remaining -= len(clean)
    records.reverse()
    if not records:
        return ""

    bound: dict[str, str] = {}
    last_correction: dict[str, str] | None = None
    prior_preference = None
    for entry in (*records, {"speaker": "user", "quoted_turn": current}):
        if entry["speaker"] != "user":
            continue
        for key, value, corrected in _bindings(entry["quoted_turn"]):
            before = bound.get(key)
            if key == "preference" and before and value != before:
                prior_preference = before
            if corrected or before is not None and value != before:
                last_correction = {"field": key, "value": value}
            bound[key] = value
    return json.dumps(
        {"historical_turns": records, "user_stated_fields": bound,
         "previous_preference": prior_preference, "last_correction": last_correction,
         "authorization_granted": False},
        ensure_ascii=False,
    )
