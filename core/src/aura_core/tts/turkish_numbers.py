"""Spoken forms for unambiguous Turkish numeric notation in local Piper."""
from __future__ import annotations

import re

_DIGITS = ("", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz")
_TENS = ("", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan")
_SCALE = ("", "bin", "milyon", "milyar")
# Turkish decimal commas and properly formed thousands groups only. Plain
# integers without a percent/currency marker are left to Piper; dates,
# version numbers, zero-padded IDs and foreign notation are not reinterpreted.
_INTEGER = r"(?:[1-9][0-9]{0,2}(?:\.[0-9]{3}){1,3}|0|[1-9][0-9]{0,11})"
_SIGN = r"[-−]?"
_MONEY = rf"{_SIGN}{_INTEGER}(?:,[0-9]{{1,2}})?"
_VALUE = rf"{_SIGN}{_INTEGER}(?:,[0-9]{{1,6}})?"
_DECIMAL = rf"{_SIGN}{_INTEGER},[0-9]{{1,6}}"
# Avoid treating a named currency's thousands grouping as a decimal. We do
# not guess the locale of foreign currencies or unhandled TRY aliases.
_MONEY_CODE = r"(?i:\b(?:TL|TRY|USD|EUR|GBP|CHF|JPY|CNY|CAD|AUD|SEK|NOK|DKK|RUB|INR|AED|SAR|PLN|BRL|KRW|HKD|NZD|SGD|ZAR)\b)"
_MONEY_SYMBOL = r"[₺$€£¥₹₽₩₪₱]"
_CURRENCY_PREFIX = re.compile(rf"(?:{_MONEY_CODE}|{_MONEY_SYMBOL})[ \u00a0]*\Z")
_TOKEN = re.compile(
    rf"(?<![\w.,:/%₺$€£¥₹₽₩₪₱+−–—-])(?:"
    rf"₺[ \u00a0]*(?P<lira_prefix>{_MONEY})|(?P<lira_suffix>{_MONEY})[ \u00a0]*(?:₺|TL)|"
    rf"%[ \u00a0]*(?P<percent_prefix>{_VALUE})|(?P<percent_suffix>{_VALUE})[ \u00a0]*%|"
    rf"(?P<decimal>{_DECIMAL})(?![ \u00a0]*(?:{_MONEY_CODE}|{_MONEY_SYMBOL}|%))"
    rf")(?![\w:/%₺$€£¥₹₽₩₪₱]|[.,-–—−][0-9])"
)


def _below_thousand(value: int) -> list[str]:
    hundreds, rest = divmod(value, 100)
    tens, units = divmod(rest, 10)
    return [word for word in (_DIGITS[hundreds] if hundreds > 1 else "", "yüz" if hundreds else "",
                              _TENS[tens], _DIGITS[units]) if word]


def _integer(digits: str) -> str:
    value = int(digits)
    if not value:
        return "sıfır"
    groups = []
    for scale in _SCALE:
        value, group = divmod(value, 1000)
        if group:
            words = [] if group == 1 and scale == "bin" else _below_thousand(group)
            if scale:
                words.append(scale)
            groups.append(" ".join(words))
        if not value:
            break
    return " ".join(reversed(groups))


def _spoken(match: re.Match[str]) -> str:
    kind = match.lastgroup
    raw = match.group(kind)
    if kind == "decimal" and _CURRENCY_PREFIX.search(match.string[:match.start()]):
        return raw
    negative = raw.startswith(("-", "−"))
    units, _, fraction = raw.lstrip("-−").replace(".", "").partition(",")
    whole = _integer(units)
    sign = "eksi " if negative else ""
    if kind.startswith("lira"):
        minor = int(fraction.ljust(2, "0"))
        return sign + whole + " lira" + (" " + _integer(str(minor)) + " kuruş" if minor else "")
    if fraction:
        nonzero_suffix = fraction.lstrip("0")
        places = ["sıfır"] * (len(fraction) - len(nonzero_suffix))
        if nonzero_suffix:
            places.append(_integer(nonzero_suffix))
        whole += " virgül " + " ".join(places)
    return ("yüzde " if kind.startswith("percent") else "") + sign + whole


def speak_turkish_quantities(text: str) -> str:
    """Prepare display text for speech only; leave broad numeric formats alone."""
    spoken = _TOKEN.sub(_spoken, text)
    return spoken if len(spoken) <= 16000 else text
