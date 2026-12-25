"""Evaluate only complete, source-verified arithmetic clauses with AURA Decimal."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel

from aura_core.quantitative_component import decimal_engine

_NUM = r"[+-]?[0-9]{1,14}(?:[.,][0-9]{1,8})?"
_UNITS = {
    "dakika": ("min", "dakika"),
    "saat": ("h", "saat"),
    "saniye": ("s", "saniye"),
    "kilogram": ("kg", "kilogram"),
    "gram": ("g", "gram"),
    "metre": ("m", "metre"),
    "santimetre": ("cm", "santimetre"),
    "milimetre": ("mm", "milimetre"),
}
_UNIT = "|".join(sorted(_UNITS, key=len, reverse=True))
_PREFIX = r"(?:[^\w\s\"'“]+\s+)?(?:önce\s+|lütfen\s+){0,2}"
_SUFFIX = r"\s*[.!?]?"
_ADD = re.compile(
    rf"{_PREFIX}({_NUM})\s*(?:({_UNIT})(?:yı|yi|ı|i|u|ü)?\s*)?"
    rf"(?:ve|ile)\s+({_NUM})\s*(?:({_UNIT})(?:yı|yi|ı|i|u|ü)?\s+)?(?:topla|hesapla){_SUFFIX}"
)
_SYMBOLIC = re.compile(rf"{_PREFIX}({_NUM})\s*([+\-*/×÷−])\s*({_NUM})\s+hesapla{_SUFFIX}")
_MULTIPLY = re.compile(rf"{_PREFIX}({_NUM})\s+(?:ve|ile)\s+({_NUM})\s+çarp{_SUFFIX}")
_CONVERSION = re.compile(
    rf"{_PREFIX}({_NUM})\s+({_UNIT})(?:yı|yi|ı|i|u|ü)?\s+"
    rf"({_UNIT})(?:ya|ye|a|e)?\s+(?:çevir|dönüştür){_SUFFIX}",
)


_RATE = re.compile(
    rf"{_PREFIX}({_NUM})\s*/\s*({_NUM})\s+(?:oranını\s+)?yüzde(?:\s+olarak)?\s+(?:hesapla|göster){_SUFFIX}"
)
_COMPARE_RATES = re.compile(
    rf"{_PREFIX}({_NUM})\s*/\s*({_NUM})\s+(?:ile|ve)\s+"
    rf"({_NUM})\s*/\s*({_NUM})\s+"
    rf"(?:oranlarını|yüzdelerini)(?:\s+ve\s+yüzde\s+puan\s+farkını)?\s+karşılaştır{_SUFFIX}"
)
_COST = re.compile(
    rf"{_PREFIX}([1-9][0-9]{{0,8}})\s+adet\s*[x×*]\s*({_NUM})\s*(tl|eur|usd|€|₺|\$)"
    rf"\s+(?:toplam\s+)?(?:maliyeti\s+hesapla|hesapla){_SUFFIX}"
)
_CURRENCIES = {"tl": "TL", "₺": "TL", "eur": "EUR", "€": "EUR", "usd": "USD", "$": "USD"}


class VerifiedCalculation(BaseModel):
    value: str
    unit: str | None = None
    operands: tuple[str, ...]
    operation: Literal["+", "-", "*", "/", "convert", "rate", "rate_comparison", "cost"]
    source: Literal["aura-decimal"] = "aura-decimal"
    details: tuple[str, ...] = ()


def calculation_clause(raw: str) -> bool:
    text = raw.strip().lower().replace("i\u0307", "i")
    return any(pattern.fullmatch(text) for pattern in (
        _ADD, _SYMBOLIC, _MULTIPLY, _CONVERSION, _RATE, _COMPARE_RATES, _COST,
    ))


def verify_calculation(raw: str) -> VerifiedCalculation | None:
    text = raw.strip().lower().replace("i\u0307", "i")
    try:
        if match := _COMPARE_RATES.fullmatch(text):
            first_num, first_den, second_num, second_den = match.groups()
            first = _percentage(first_num, first_den)
            second = _percentage(second_num, second_den)
            # Select the winner from the explicit input fractions, not rounded percentages.
            d = decimal_engine.parse_decimal
            first_scaled = decimal_engine.calculate_decimal(d(first_num), "*", d(second_den))
            second_scaled = decimal_engine.calculate_decimal(d(second_num), "*", d(first_den))
            difference = decimal_engine.calculate_decimal(max(first, second), "-", min(first, second))
            visible_delta = decimal_engine.decimal_text(difference)
            if visible_delta == "0" and first_scaled != second_scaled:
                visible_delta = f"< 0,{'0' * 23}1"
            return VerifiedCalculation(
                value=visible_delta, unit="yüzde puan",
                operands=match.groups(), operation="rate_comparison",
                details=(
                    f"İlk oran ({first_num}/{first_den}): %{decimal_engine.decimal_text(first)}.",
                    f"İkinci oran ({second_num}/{second_den}): %{decimal_engine.decimal_text(second)}.",
                    ("Oranlar eşit." if first_scaled == second_scaled else
                     "İlk oran daha yüksek." if first_scaled > second_scaled else "İkinci oran daha yüksek."),
                    "Pay ve paydalar yalnızca verdiğin sayılardır.",
                ),
            )
        if match := _RATE.fullmatch(text):
            a, b = match.groups()
            return VerifiedCalculation(
                value=decimal_engine.decimal_text(_percentage(a, b)), unit="%",
                operands=(a, b), operation="rate", details=("Pay ve payda verdiğin sayılardır.",),
            )
        if match := _COST.fullmatch(text):
            amount, price, currency = match.groups()
            cost = decimal_engine.parse_decimal(price)
            if cost < 0:
                return None
            total = decimal_engine.calculate_decimal(decimal_engine.parse_decimal(amount), "*", cost)
            return VerifiedCalculation(
                value=decimal_engine.decimal_text(total), unit=_CURRENCIES[currency],
                operands=(amount, price, currency), operation="cost",
                details=("Yalnız adet × birim fiyat; vergi, indirim veya kur eklenmedi.",),
            )
        if match := _CONVERSION.fullmatch(text):
            value, source, target = match.groups()
            result = decimal_engine.convert_decimal_unit(
                decimal_engine.parse_decimal(value), _UNITS[source][0], _UNITS[target][0],
            )
            return VerifiedCalculation(value=decimal_engine.decimal_text(result), unit=_UNITS[target][1],
                                       operands=(value, source, target), operation="convert")
        unit = None
        if match := _ADD.fullmatch(text):
            left, unit_left, right, unit_right = match.groups()
            if unit_left and unit_left != unit_right:
                return None  # Do not silently give mixed units a shared scale.
            unit = unit_right or unit_left
            operation = "+"
        elif match := _SYMBOLIC.fullmatch(text):
            left, operation, right = match.groups()
            operation = {"×": "*", "÷": "/", "−": "-"}.get(operation, operation)
        elif match := _MULTIPLY.fullmatch(text):
            left, right = match.groups()
            operation = "*"
        else:
            return None
        result = decimal_engine.calculate_decimal(
            decimal_engine.parse_decimal(left), operation, decimal_engine.parse_decimal(right),
        )
        return VerifiedCalculation(value=decimal_engine.decimal_text(result),
                                   unit=_UNITS[unit][1] if unit else None,
                                   operands=(left, right), operation=operation)
    except (ValueError, ArithmeticError):
        return None


def _percentage(numerator: str, denominator: str):
    d = decimal_engine.parse_decimal
    num, den = d(numerator), d(denominator)
    if den <= 0 or num < 0 or num > den:
        raise ValueError("Invalid count ratio")
    return decimal_engine.calculate_decimal(
        decimal_engine.calculate_decimal(num, "*", d("100")), "/", den,
    )


def quantitative_reply(raw: str) -> str | None:
    if not calculation_clause(raw):
        return None
    result = verify_calculation(raw)
    if result is None:
        return "Core bu hesabı doğrulamadı. Sayıları, birimleri ve işlem biçimini kontrol eder misin?"
    rendered = f"%{result.value}" if result.unit == "%" else " ".join(
        item for item in (result.value, result.unit) if item
    )
    return " ".join((f"Sonuç: {rendered}.", *result.details))
