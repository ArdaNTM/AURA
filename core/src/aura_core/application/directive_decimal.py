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


class VerifiedCalculation(BaseModel):
    value: str
    unit: str | None = None
    operands: tuple[str, ...]
    operation: Literal["+", "-", "*", "/", "convert"]
    source: Literal["aura-decimal"] = "aura-decimal"


def calculation_clause(raw: str) -> bool:
    text = raw.strip().lower().replace("i\u0307", "i")
    return any(pattern.fullmatch(text) for pattern in (_ADD, _SYMBOLIC, _MULTIPLY, _CONVERSION))


def verify_calculation(raw: str) -> VerifiedCalculation | None:
    text = raw.strip().lower().replace("i\u0307", "i")
    try:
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
