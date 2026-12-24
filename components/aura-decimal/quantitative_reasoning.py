# SPDX-License-Identifier: MIT
"""Standalone decimal arithmetic and same-dimension unit conversions."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
import re
from types import MappingProxyType
from typing import Final

_NUMBER = r"[+-]?[0-9]{1,14}(?:[.,][0-9]{1,8})?"
_NUMERIC_LITERAL = re.compile(_NUMBER, re.ASCII)


@dataclass(frozen=True)
class Unit:
    dimension: str
    scale: Decimal


_UNITS: Final = MappingProxyType({
    "s": Unit("duration", Decimal("1")),
    "ms": Unit("duration", Decimal("0.001")),
    "min": Unit("duration", Decimal("60")),
    "h": Unit("duration", Decimal("3600")),
    "g": Unit("mass", Decimal("1")),
    "kg": Unit("mass", Decimal("1000")),
    "W": Unit("power", Decimal("1")),
    "kW": Unit("power", Decimal("1000")),
    "Wh": Unit("energy", Decimal("1")),
    "kWh": Unit("energy", Decimal("1000")),
    "MWh": Unit("energy", Decimal("1000000")),
    "count": Unit("count", Decimal("1")),
    "m": Unit("length", Decimal("1")),
    "cm": Unit("length", Decimal("0.01")),
    "mm": Unit("length", Decimal("0.001")),
})


def parse_decimal(value: str) -> Decimal:
    """Parse bounded, ungrouped decimal input; never accept binary floats."""
    if type(value) is not str or _NUMERIC_LITERAL.fullmatch(value) is None:
        raise ValueError("Invalid decimal literal")
    try:
        return Decimal(value.replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError("Invalid decimal literal") from exc


def calculate_decimal(left: Decimal, operation: str, right: Decimal) -> Decimal:
    """Use one fixed precision/context for ordinary and evidentiary arithmetic."""
    if (type(left) is not Decimal or type(right) is not Decimal
            or not left.is_finite() or not right.is_finite()):
        raise ValueError("Finite Decimal operands required")
    with localcontext() as ctx:
        ctx.prec = 48
        if operation == "+":
            return left + right
        if operation in ("-", "−"):
            return left - right
        if operation in ("*", "×"):
            return left * right
        if operation in ("/", "÷") and right:
            return left / right
        raise ValueError("Invalid or undefined operation")


def decimal_text(value: Decimal, *, language: str = "tr") -> str:
    """Render a finite number without introducing floating point."""
    if type(value) is not Decimal or not value.is_finite():
        raise ValueError("Finite Decimal required")
    # Keep recurring division bounded and avoid scientific notation.
    if value.adjusted() > 63:
        raise ValueError("Decimal display range exceeded")
    with localcontext() as ctx:
        ctx.prec = 90
        rounded = value.quantize(Decimal("1e-24"), rounding=ROUND_HALF_EVEN) if value.as_tuple().exponent < -24 else value
        result = format(rounded if rounded else Decimal(0), "f")
    if "." in result:
        result = result.rstrip("0").rstrip(".")
    return result.replace(".", ",") if language == "tr" else result


def convert_decimal_unit(value: Decimal, source: str, target: str) -> Decimal:
    """Convert only in the same dimension, with the Core Decimal context."""
    a, b = _UNITS.get(source), _UNITS.get(target)
    if a is None or b is None or a.dimension != b.dimension:
        raise ValueError("Incompatible quantity units")
    return calculate_decimal(calculate_decimal(value, "*", a.scale), "/", b.scale)
