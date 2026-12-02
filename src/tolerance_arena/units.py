# SPDX-License-Identifier: EUPL-1.2
"""Unit normalization at the input boundary.

Millimetres and degrees are the canonical units (engineering invariants). A quantity may arrive as
a plain number, a numeric string, or a number with a supported unit spelling. It is converted once
with decimal arithmetic, so ``1.5 mm``, ``1500 um`` and ``0.0015 m`` are the same admitted value.
Booleans, non-finite values, unknown units and malformed strings raise :class:`UnitError`.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal

Dimension = Literal["length", "angle"]

BASE_UNIT: dict[str, str] = {"length": "mm", "angle": "deg"}
_PI = Decimal("3.14159265358979323846264338327950288419716939937510582097494")
_PRECISION = 50

_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_QUANTITY = re.compile(rf"^\s*({_NUMBER})\s*([A-Za-zµμ°]+)?\s*$")
_BARE_NUMBER = re.compile(rf"^\s*({_NUMBER})\s*$")

_LENGTH_FACTORS: dict[str, Decimal] = {
    "mm": Decimal(1),
    "millimetre": Decimal(1),
    "millimetres": Decimal(1),
    "millimeter": Decimal(1),
    "millimeters": Decimal(1),
    "cm": Decimal(10),
    "centimetre": Decimal(10),
    "centimetres": Decimal(10),
    "centimeter": Decimal(10),
    "centimeters": Decimal(10),
    "m": Decimal(1000),
    "metre": Decimal(1000),
    "metres": Decimal(1000),
    "meter": Decimal(1000),
    "meters": Decimal(1000),
    "um": Decimal("0.001"),
    "µm": Decimal("0.001"),
    "μm": Decimal("0.001"),
    "micron": Decimal("0.001"),
    "microns": Decimal("0.001"),
    "micrometre": Decimal("0.001"),
    "micrometres": Decimal("0.001"),
    "micrometer": Decimal("0.001"),
    "micrometers": Decimal("0.001"),
}
_ANGLE_FACTORS: dict[str, Decimal] = {
    "deg": Decimal(1),
    "degree": Decimal(1),
    "degrees": Decimal(1),
    "°": Decimal(1),
    "rad": Decimal(180) / _PI,
    "radian": Decimal(180) / _PI,
    "radians": Decimal(180) / _PI,
}
_FACTORS: dict[str, dict[str, Decimal]] = {"length": _LENGTH_FACTORS, "angle": _ANGLE_FACTORS}
_CANONICAL_SPELLING = {
    "length": {
        "mm": "mm",
        "millimetre": "mm",
        "millimetres": "mm",
        "millimeter": "mm",
        "millimeters": "mm",
        "cm": "cm",
        "centimetre": "cm",
        "centimetres": "cm",
        "centimeter": "cm",
        "centimeters": "cm",
        "m": "m",
        "metre": "m",
        "metres": "m",
        "meter": "m",
        "meters": "m",
        "um": "um",
        "µm": "um",
        "μm": "um",
        "micron": "um",
        "microns": "um",
        "micrometre": "um",
        "micrometres": "um",
        "micrometer": "um",
        "micrometers": "um",
    },
    "angle": {
        "deg": "deg",
        "degree": "deg",
        "degrees": "deg",
        "°": "deg",
        "rad": "rad",
        "radian": "rad",
        "radians": "rad",
    },
}


class UnitError(ValueError):
    """A quantity or unit is malformed, unsupported or not a plain finite number."""


def _check_dimension(dimension: str) -> None:
    if dimension not in _FACTORS:
        raise UnitError(f"unknown dimension {dimension!r}")


def canonical_unit(unit: object, dimension: Dimension) -> str:
    """The canonical spelling of ``unit`` in ``dimension`` (``millimetres`` -> ``mm``)."""
    _check_dimension(dimension)
    if not isinstance(unit, str):
        raise UnitError(f"unit must be text, got {unit!r}")
    key = unit.strip().lower()
    try:
        return _CANONICAL_SPELLING[dimension][key]
    except KeyError:
        raise UnitError(f"unsupported {dimension} unit {unit!r}") from None


def _decimal_value(value: object) -> Decimal:
    if isinstance(value, bool):
        raise UnitError(f"a boolean is not a quantity: {value!r}")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, float):
        result = Decimal(str(value))
    else:
        raise UnitError(f"a quantity must be a number, got {value!r}")
    if not result.is_finite():
        raise UnitError(f"a quantity must be finite, got {value!r}")
    return result


def _to_base(number: Decimal, unit: str, dimension: Dimension) -> float:
    factor = _FACTORS[dimension][unit]
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        return float(number * factor)


def _from_base(number: Decimal, unit: str, dimension: Dimension) -> float:
    factor = _FACTORS[dimension][unit]
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        return float(number / factor)


def parse_quantity(value: object, dimension: Dimension, *, unit: object = None) -> float:
    """``value`` as a finite float in the base unit of ``dimension``.

    With ``unit``, ``value`` must be a plain number in that unit. Without it, a string may carry
    its own unit; a bare number is already in the base unit (mm or deg).
    """
    _check_dimension(dimension)
    if unit is not None:
        canonical = canonical_unit(unit, dimension)
        if isinstance(value, str):
            match = _BARE_NUMBER.fullmatch(value)
            if match is None:
                raise UnitError(f"{value!r} is not a plain number in {canonical}")
            number = Decimal(match.group(1))
        else:
            number = _decimal_value(value)
        return _to_base(number, canonical, dimension)
    if isinstance(value, str):
        match = _QUANTITY.fullmatch(value)
        if match is None:
            raise UnitError(f"{value!r} is not a number with an optional unit")
        number = Decimal(match.group(1))
        spelling = match.group(2)
        if spelling is None:
            return float(number)
        return _to_base(number, canonical_unit(spelling, dimension), dimension)
    return float(_decimal_value(value))


def length_to_mm(value: object, unit: object) -> float:
    """``value`` given in ``unit`` as millimetres."""
    return parse_quantity(value, "length", unit=unit)


def length_from_mm(value_mm: object, unit: object) -> float:
    """``value_mm`` converted to ``unit``."""
    canonical = canonical_unit(unit, "length")
    return _from_base(_decimal_value(value_mm), canonical, "length")


def angle_to_deg(value: object, unit: object) -> float:
    """``value`` given in ``unit`` as degrees."""
    return parse_quantity(value, "angle", unit=unit)


def angle_from_deg(value_deg: object, unit: object) -> float:
    """``value_deg`` converted to ``unit``."""
    canonical = canonical_unit(unit, "angle")
    return _from_base(_decimal_value(value_deg), canonical, "angle")


def canonical_decimal(value: object) -> str:
    """A plain, stable decimal rendering: no exponent, no trailing zeros, ``-0`` is ``0``."""
    number = _decimal_value(value)
    if number == 0:
        return "0"
    with localcontext() as ctx:
        ctx.prec = _PRECISION
        try:
            normalized = number.normalize()
        except InvalidOperation:
            normalized = number
    return format(normalized, "f")
