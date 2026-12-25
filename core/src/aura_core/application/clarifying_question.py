"""Restate an explicit Turkish choice as a question without inventing options."""
from __future__ import annotations

import re

_PARTICLE = r"(?:mı|mi|mu|mü)"
_OPTION = r"[^\n;!?.,\"“”]{1,72}"
_ASK = (
    r"(?:diye\s+sor|olduğunu\s+sor|olacağını\s+sor|"
    r"seçeceğimi\s+sor|tercih\s+ettiğimi\s+sor)"
)
_TWO_OPTIONS = re.compile(
    rf"(?:lütfen\s+)?(?:bana\s+)?(?P<left>{_OPTION})\s+(?P<left_q>{_PARTICLE})"
    rf"\s*(?:,\s*|yoksa\s+|veya\s+|ya\s+da\s+)?"
    rf"(?P<right>{_OPTION})\s+(?P<right_q>{_PARTICLE})\s+{_ASK}[.!?]?",
    re.I,
)
_ENUMERATED = re.compile(
    r"(?:lütfen\s+)?(?:bana\s+)?(?:hangisini seçtiğimi|hangisini seçeceğimi|"
    r"hangisini tercih ettiğimi|hangisini istediğimi)\s+sor\s*:\s*(?P<values>[^\n;!?]{3,250})",
    re.I,
)
_SEPARATOR = re.compile(r"\s*(?:,|/|\bya da\b|\bveya\b)\s*", re.I)
_DISALLOWED = re.compile(
    r"\b(?:sonra|ardından|sakın|asla|eğer|sadece|gönder\w*|sil\w*|çalıştır\w*|"
    r"yükle\w*|yolla\w*|satın al\w*|hazırla\w*|oluştur\w*|hesapla\w*|"
    r"talimat\w*|soru\w*|sor\w*|(?:değil|yerine)\b)\b", re.I,
)


def _trim(value: str) -> str:
    return " ".join(value.strip(" \t.!?").split())


def _valid(options: list[str]) -> bool:
    return (2 <= len(options) <= 4 and len({item.casefold() for item in options}) == len(options)
            and all(1 <= len(item) <= 72 and re.fullmatch(_OPTION, item) is not None
                    and not re.search(r"(?<![0-9]):|:(?![0-9])", item)
                    and not _DISALLOWED.search(item) for item in options))


def clarify_explicit_options(message: str) -> str | None:
    text = message.strip()
    if match := _TWO_OPTIONS.fullmatch(text):
        left, right = _trim(match["left"]), _trim(match["right"])
        if not _valid([left, right]):
            return None
        return f"{left} {match['left_q'].lower()}, {right} {match['right_q'].lower()}?"
    if match := _ENUMERATED.fullmatch(text):
        choices = [_trim(item) for item in _SEPARATOR.split(match["values"])]
        if not _valid(choices):
            return None
        before = ", ".join(choices[:-1])
        return f"Hangisini tercih edersin: {before} yoksa {choices[-1]}?"
    return None
