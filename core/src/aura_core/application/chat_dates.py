"""Parse explicitly supplied calendar dates without assumptions about year or locale."""
from __future__ import annotations

from datetime import date
import re

_MONTHS = {
    name: index for index, name in enumerate(
        ("ocak", "şubat", "mart", "nisan", "mayıs", "haziran", "temmuz",
         "ağustos", "eylül", "ekim", "kasım", "aralık"), 1,
    )
}
_NUMERIC = re.compile(r"[0-9]{1,2}[./][0-9]{1,2}[./][0-9]{4}\Z")
_ISO = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_NAMED = re.compile(r"([0-9]{1,2})\s+([a-zçğıöşü]+)\s+([0-9]{4})\Z")
_LABEL = re.compile(r"^tarih(?:i)?\s*:\s*")


def parse_explicit_date(raw: str) -> date | None:
    text = _LABEL.sub("", raw.strip().lower().replace("i\u0307", "i")).rstrip(".!?").strip()
    try:
        if _ISO.fullmatch(text):
            return date.fromisoformat(text)
        if _NUMERIC.fullmatch(text):
            day, month, year = (int(part) for part in re.split(r"[./]", text))
            return date(year, month, day)
        if match := _NAMED.fullmatch(text):
            month = _MONTHS.get(match[2])
            if month is not None:
                return date(int(match[3]), month, int(match[1]))
    except ValueError:
        pass
    return None
