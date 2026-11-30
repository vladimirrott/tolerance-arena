# SPDX-License-Identifier: EUPL-1.2
"""``NativeMeasurement`` refuses to hold a value no kernel query can produce."""

from __future__ import annotations

import math

import pytest

from tolerance_arena.kernel_types import NativeMeasurement

ORIGIN = (0.0, 0.0, 0.0)
FAR = (2.0, 0.0, 0.0)


def test_a_plausible_measurement_is_accepted():
    measurement = NativeMeasurement(2.0, ORIGIN, FAR, False, 1)
    assert measurement.distance_mm == 2.0 and measurement.inner_solution is False


def test_a_zero_distance_is_accepted_because_touching_shapes_measure_zero():
    assert NativeMeasurement(0.0, ORIGIN, ORIGIN, True, 3).solution_count == 3


@pytest.mark.parametrize(
    "kwargs",
    [
        {"distance_mm": math.nan},
        {"distance_mm": math.inf},
        {"distance_mm": -math.inf},
        {"distance_mm": -9.0},
        {"distance_mm": 2},
        {"distance_mm": True},
        {"distance_mm": "2.0"},
        {"point_on_first_mm": (math.nan, 0.0, 0.0)},
        {"point_on_second_mm": (0.0, math.inf, 0.0)},
        {"point_on_first_mm": (0.0, 0.0)},
        {"point_on_second_mm": (0.0, 0.0, 0.0, 0.0)},
        {"point_on_first_mm": (0, 0, 0)},
        {"point_on_second_mm": (True, 0.0, 0.0)},
        {"point_on_first_mm": "abc"},
        {"inner_solution": "yes"},
        {"inner_solution": 1},
        {"solution_count": 0},
        {"solution_count": -1},
        {"solution_count": True},
        {"solution_count": 1.0},
    ],
    ids=lambda kwargs: ",".join(f"{k}={v!r}" for k, v in kwargs.items()),
)
def test_an_illegal_measurement_cannot_be_constructed(kwargs):
    good = {
        "distance_mm": 2.0,
        "point_on_first_mm": ORIGIN,
        "point_on_second_mm": FAR,
        "inner_solution": False,
        "solution_count": 1,
    }
    NativeMeasurement(**good)  # the control: the same call without the defect is fine
    with pytest.raises(ValueError):
        NativeMeasurement(**{**good, **kwargs})
