"""Opt-in answers to exact Turkish clock questions without model inference."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_TIMEZONE = re.compile(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", re.ASCII)
_CLOCK = frozenset({"saat kaç", "şu an saat kaç", "saat şu an kaç"})
_WEEKDAY = frozenset({"bugün günlerden ne", "bugün günlerden hangi gün", "bugün hangi gün"})
_DATE = frozenset({"bugünün tarihi ne", "bugünün tarihi nedir", "bugün ayın kaçı", "bugün tarih ne"})
_DAYS = ("pazartesi", "salı", "çarşamba", "perşembe", "cuma", "cumartesi", "pazar")
_MONTHS = ("Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
           "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık")
_UNITS = ("sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz")
_TENS = ("", "on", "yirmi", "otuz", "kırk", "elli")


def configured_zone(value: str) -> ZoneInfo | None:
    if not value:
        return None
    if len(value) <= 128 and _TIMEZONE.fullmatch(value):
        try:
            return ZoneInfo(value)
        except ZoneInfoNotFoundError:
            pass
    raise ValueError("AURA_LOCAL_CLOCK_TIMEZONE geçerli bir IANA saat dilimi olmalı.")


def _small_number(value: int) -> str:
    if value < 10:
        return _UNITS[value]
    decade, unit = divmod(value, 10)
    return _TENS[decade] + (" " + _UNITS[unit] if unit else "")


def _clock_command(text: str) -> str:
    if len(text) > 80:
        return ""
    lowered = unicodedata.normalize("NFC", text).translate(str.maketrans("Iİ", "ıi")).lower()
    return " ".join(lowered.strip().rstrip(".!?").split())


def is_exact_clock_question(text: str) -> bool:
    return _clock_command(text) in _CLOCK | _WEEKDAY | _DATE


def exact_clock_reply(text: str, zone: ZoneInfo, *, now: datetime | None = None) -> str | None:
    command = _clock_command(text)
    if command not in _CLOCK | _WEEKDAY | _DATE:
        return None
    local = datetime.now(zone) if now is None else now.astimezone(zone)
    if command in _CLOCK:
        # Speak time directly so Piper doesn't read the colon or decimal point.
        hour = _small_number(local.hour)
        minute = _small_number(local.minute)
        if local.minute == 0:
            return f"Saat tam {hour}."
        minute = f"sıfır {minute}" if local.minute < 10 else minute
        return f"Saat {hour} {minute}."
    weekday = _DAYS[local.weekday()]
    if command in _WEEKDAY:
        return f"Bugün {weekday}."
    return f"Bugün {local.day} {_MONTHS[local.month - 1]} {local.year}, {weekday}."
