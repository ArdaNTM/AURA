"""Deterministic, bounded text normalization for local spoken output.

Only presentation is transformed; model/tool results and audit evidence remain
unchanged. In particular URLs and fenced code are never spoken verbatim.
"""
from __future__ import annotations

import html
import re
import unicodedata


# Local speech engines can announce pictogram names ("ağzı açık gülme")
# verbatim. Omit pictograms without deleting ordinary mathematical notation,
# currency, Turkish characters, or the digit in an emoji-style keycap.
_SPOKEN_PICTOGRAMS = re.compile(r"[\U0001f1e6-\U0001f1ff\U0001f300-\U0001faff\u2600-\u26ff\u2700-\u27bf]")
_EMOJI_FORMAT = re.compile(r"[\ufe0e\ufe0f\u20e3]")


def clean_for_speech(source: str) -> str:
    text = source[:16000]
    # Decode bounded nested HTML escapes *before* filtering markup and URLs:
    # escaped links must not bypass presentation-only speech sanitization.
    for _ in range(2):
        text = html.unescape(text)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    text = re.sub(
        r"(?is)<(?P<tag>script|style)[^>]*>.*?</(?P=tag)>", " ", text
    )
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"!?\[([^\]]*)\]\(\s*(?:https?://|www\.)[^)]*\)", r"\1", text, flags=re.I)
    text = re.sub(r"(?<!\w)(?:https?://|www\.)[^\s<>{}\[\]\"']+", " ", text, flags=re.I)
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*(?:[-*+]|\d+[.)])\s+", "", text)
    text = re.sub(r"(?m)^\s*>\s*", "", text)
    text = re.sub(r"\*\*([^*]+)\*\*|__([^_]+)__", lambda m: m[1] or m[2], text)
    text = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)|(?<!\w)_([^_\n]+)_(?!\w)", lambda m: m[1] or m[2], text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"<[^>]*>", " ", text)
    text = re.sub(r"\[\^?\d+\]|\[kaynak\s*\d+\]", " ", text, flags=re.I)
    text = re.sub(r"[*#`~_]+", " ", text)
    text = _EMOJI_FORMAT.sub("", text)
    text = _SPOKEN_PICTOGRAMS.sub(" ", text)
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    return re.sub(r"\s+", " ", text).strip()
