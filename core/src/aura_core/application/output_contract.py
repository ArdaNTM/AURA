"""Verify bounded output shapes using only explicit current-user instructions.

Formatting checks do not verify semantic completeness or authorize actions.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Literal

Unit = Literal["line", "item", "sentence", "word", "character"]
_UNITS: dict[str, Unit] = {
    "satır": "line", "madde": "item", "cümle": "sentence",
    "kelime": "word", "sözcük": "word", "karakter": "character",
}
_NAMES = {"line": "satır", "item": "madde", "sentence": "cümle",
          "word": "kelime", "character": "karakter"}
_NUMBERS = {
    word: index for index, word in enumerate(
        ("bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz", "on"), 1,
    )
}
_QUOTED = re.compile(r'```[\s\S]*?```|`[^`\n]*`|"(?:[^"\\]|\\.)*"|“[^”]*”')
_COUNT = r"(?P<count>[1-9][0-9]{0,2}|" + "|".join(_NUMBERS) + r")"
_UNIT = r"(?P<unit>" + "|".join(_UNITS) + r")"
_STRUCTURE = re.compile(
    rf"\b(?:(?P<mode>tam(?: olarak)?|sadece|yalnızca|en az|en fazla)\s+)"
    rf"{_COUNT}\s+{_UNIT}(?:yle|lik|de|da|yi|yı|i|ı)?\b"
    rf"|\b(?P<exact_count>[1-9][0-9]{{0,2}}|{'|'.join(_NUMBERS)})\s+"
    rf"(?P<exact_unit>{'|'.join(_UNITS)})(?:yle|de|da)?\s+"
    r"(?:yaz|ver|yanıtla|cevapla|özetle|açıkla|listele)\b"
)
_NON_DIRECTIVE = re.compile(
    r"\b(?:kaç|nedir|mı|mi|mu|mü|olmasın|olmasınlar|yazma|verme|sorma)\b"
)
_BULLET = re.compile(r"(?:[-*•]\s+|[1-9][0-9]{0,2}[.)]\s+)\S")
_WORD = re.compile(r"[^\W_]+(?:['’\-][^\W_]+)*", re.UNICODE)
_SENTENCE_BOUNDARY = re.compile(r'(?<=[.!?])\s+')
_ABBREVIATION = re.compile(r"\b(?:dr|bknz|bkz|vb|vs|örn|prof|doç|sn|mr|mrs)\.", re.I)
_CONFLICT = "İstenen biçim sınırları birbiriyle çelişiyor."
INVALID_OUTPUT = "Model, istediğin çıktı biçimini tamamlayamadı."


@dataclass(frozen=True, slots=True)
class OutputLimit:
    unit: Unit
    minimum: int | None
    maximum: int | None


@dataclass(frozen=True, slots=True)
class OutputContract:
    limits: tuple[OutputLimit, ...]

    def guidance(self) -> str:
        items = []
        for limit in self.limits:
            if limit.minimum == limit.maximum:
                amount = f"tam {limit.minimum}"
            else:
                bounds = []
                if limit.minimum is not None:
                    bounds.append(f"en az {limit.minimum}")
                if limit.maximum is not None:
                    bounds.append(f"en fazla {limit.maximum}")
                amount = " ve ".join(bounds)
            items.append(f"{amount} {_NAMES[limit.unit]}")
        return (
            "Geçerli kullanıcı mesajındaki açık çıktı biçimi: " + "; ".join(items)
            + ". İstenen her çıktıyı ve koşulu koru; hiçbir dış işlem yaptığını iddia etme."
            + (" Maddeler için yalnız satır başında madde işareti veya sıra numarası kullan."
               if any(item.unit == "item" for item in self.limits) else "")
        )

    def accepts(self, content: str) -> bool:
        if not content.strip():
            return False
        for limit in self.limits:
            count = _measure(content, limit.unit)
            if (count is None
                    or limit.minimum is not None and count < limit.minimum
                    or limit.maximum is not None and count > limit.maximum):
                return False
        return True


def parse_output_contract(message: str) -> OutputContract | None:
    """Intersect only literal bounds found outside quotes in the current request."""
    message = _QUOTED.sub(" ", message).lower().replace("i\u0307", "i")
    limits: dict[Unit, tuple[int | None, int | None]] = {}
    for match in _STRUCTURE.finditer(message):
        left = max(message.rfind(p, 0, match.start()) for p in (".", "!", "?", ";", "\n")) + 1
        tail = [p for c in ".!?;\n" if (p := message.find(c, match.end())) >= 0]
        right = min(tail, default=len(message))
        if _NON_DIRECTIVE.search(message[left:right]):
            continue
        token = match["count"] or match["exact_count"]
        count = int(token) if token.isascii() and token.isdecimal() else _NUMBERS[token]
        unit = _UNITS[match["unit"] or match["exact_unit"]]
        mode = match["mode"]
        minimum, maximum = limits.get(unit, (None, None))
        if mode != "en fazla":
            minimum = count if minimum is None else max(minimum, count)
        if mode != "en az":
            maximum = count if maximum is None else min(maximum, count)
        if minimum is not None and maximum is not None and minimum > maximum:
            raise ValueError(_CONFLICT)
        limits[unit] = (minimum, maximum)
    if not limits:
        return None
    return OutputContract(tuple(OutputLimit(unit, lo, hi) for unit, (lo, hi) in limits.items()))


def _measure(content: str, unit: Unit) -> int | None:
    text = content.strip()
    if unit == "character":
        return len(text)
    if unit == "word":
        return len(_WORD.findall(text))
    if unit in {"line", "item"}:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if unit == "item" and not all(_BULLET.match(line) for line in lines):
            return None
        return len(lines)
    if _ABBREVIATION.search(text) or not text.endswith((".", "!", "?")):
        return None
    return len(_SENTENCE_BOUNDARY.split(text))
