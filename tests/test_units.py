# SPDX-License-Identifier: EUPL-1.2
"""Unit normalization at the input boundary (issue 7, typed-verifier).

The canonical length is the millimetre and the canonical angle is the degree. A quantity may be
written as a plain number, a numeric string, or a number with a supported unit. Booleans,
non-finite values and unknown units are refused, never coerced.
"""

from __future__ import annotations

import math
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tolerance_arena import units


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.5 mm", 1.5),
        ("1.5 millimetre", 1.5),
        ("1.5 millimeters", 1.5),
        ("0.15 cm", 1.5),
        ("0.0015 m", 1.5),
        ("1500 um", 1.5),
        ("1500 µm", 1.5),
        ("1500 μm", 1.5),
        ("1.5", 1.5),
        ("-0.0 mm", 0.0),
    ],
)
def test_length_spellings_normalize_to_millimetres(text, expected):
    assert units.parse_quantity(text, "length") == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("45 deg", 45.0),
        ("45 degree", 45.0),
        ("45 degrees", 45.0),
        ("45°", 45.0),
        ("0.7853981633974483 rad", 45.0),
        ("3.141592653589793 rad", 180.0),
    ],
)
def test_angle_spellings_normalize_to_degrees(text, expected):
    assert math.isclose(units.parse_quantity(text, "angle"), expected, rel_tol=1e-12)


@pytest.mark.parametrize(
    "value",
    [
        True,
        False,
        None,
        float("nan"),
        float("inf"),
        float("-inf"),
        "nan",
        "inf",
        "",
        "1,5 mm",
        "1.5 mm extra",
        "1.5 furlongs",
        "mm",
        "0x10",
        object(),
    ],
)
def test_a_quantity_is_never_coerced(value):
    with pytest.raises(units.UnitError):
        units.parse_quantity(value, "length")


@pytest.mark.parametrize(
    ("value", "dimension"),
    [("1 rad", "length"), ("1 mm", "angle"), ("1 deg", "length"), ("1 m", "angle")],
)
def test_a_unit_from_the_wrong_dimension_is_refused(value, dimension):
    with pytest.raises(units.UnitError):
        units.parse_quantity(value, dimension)


def test_an_explicit_unit_argument_reads_a_plain_number_only():
    assert units.parse_quantity("1.5", "length", unit="m") == 1500.0
    assert units.parse_quantity(1.5, "length", unit="m") == 1500.0
    with pytest.raises(units.UnitError):
        units.parse_quantity("1.5 mm", "length", unit="m")


def test_canonical_unit_spellings():
    assert units.canonical_unit("millimetres", "length") == "mm"
    assert units.canonical_unit("µm", "length") == "um"
    assert units.canonical_unit("degrees", "angle") == "deg"
    assert units.canonical_unit("°", "angle") == "deg"
    assert units.canonical_unit("radians", "angle") == "rad"
    with pytest.raises(units.UnitError):
        units.canonical_unit("inch", "length")


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0.0, "0"),
        (-0.0, "0"),
        (1.5, "1.5"),
        (1.50, "1.5"),
        (46.0, "46"),
        (1e-7, "0.0000001"),
        (Decimal("1.500"), "1.5"),
        (Decimal("1E+3"), "1000"),
    ],
)
def test_canonical_decimal_is_plain_and_stable(value, text):
    assert units.canonical_decimal(value) == text


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), "1.5"])
def test_canonical_decimal_refuses_non_numbers(value):
    with pytest.raises(units.UnitError):
        units.canonical_decimal(value)


@settings(max_examples=200, deadline=None)
@given(
    value=st.floats(-1e6, 1e6, allow_nan=False, allow_infinity=False),
    unit=st.sampled_from(["mm", "cm", "m", "um"]),
)
def test_property_length_conversion_round_trips(value, unit):
    there = units.length_to_mm(value, unit)
    back = units.length_from_mm(there, unit)
    assert math.isclose(back, value, rel_tol=1e-12, abs_tol=1e-12)


@settings(max_examples=200, deadline=None)
@given(
    value=st.floats(-1e4, 1e4, allow_nan=False, allow_infinity=False),
    unit=st.sampled_from(["deg", "rad"]),
)
def test_property_angle_conversion_round_trips(value, unit):
    there = units.angle_to_deg(value, unit)
    back = units.angle_from_deg(there, unit)
    assert math.isclose(back, value, rel_tol=1e-12, abs_tol=1e-12)
