"""The result of a pose measurement: witness points, the overlap flag and what it refuses.

The kernel is not involved: each case feeds ``result_from_native`` a ``NativeMeasurement`` shaped
like one of the answers the kernel gives (tests/test_relations.py records them: a gap, an overlap
with distance 0, an inclusion with the inclusion flag, and a touch below 1e-9 mm).
"""

from __future__ import annotations

import math

import pytest

from tolerance_arena.assembly import measure
from tolerance_arena.assembly import types as t
from tolerance_arena.kernel_types import NativeMeasurement

ASSEMBLY = t.Assembly(
    id="demo",
    parts={"post": object(), "flap": object(), "pad": object()},
    joint=t.JointSpec(
        id="hinge",
        kind="revolute",
        fixed_part="post",
        moving_part="flap",
        axis=(0.0, 0.0, 1.0),
        origin_mm=(0.0, 0.0, 0.0),
        range=(0.0, 90.0),
    ),
    deviation=t.DeviationSpec(
        id="shift", part="post", direction=(1.0, 0.0, 0.0), range_mm=(-1.0, 1.0)
    ),
    requirement=t.RequirementSpec(
        id="gap", type="minimum_clearance", parts=("flap", "pad"), minimum_mm=1.5
    ),
    source="test",
)


def native(distance=2.0, *, inner=False, first=(1.0, 2.0, 3.0), second=(4.0, 5.0, 6.0)):
    return NativeMeasurement(
        distance_mm=distance,
        point_on_first_mm=first,
        point_on_second_mm=second,
        inner_solution=inner,
        solution_count=1,
    )


def test_a_gap_keeps_the_kernel_distance_and_the_witness_points():
    result = measure.result_from_native(ASSEMBLY, 30.0, -0.5, native(2.25))
    assert result.distance_mm == 2.25
    assert result.overlap is False
    assert result.point_on_first_mm == (1.0, 2.0, 3.0)
    assert result.point_on_second_mm == (4.0, 5.0, 6.0)


def test_the_result_names_the_requirement_parts_in_order_and_the_pose():
    result = measure.result_from_native(ASSEMBLY, 30, -1, native())
    assert result.parts == ("flap", "pad")
    assert result.q == 30.0 and type(result.q) is float
    assert result.delta_mm == -1.0 and type(result.delta_mm) is float


def test_a_zero_distance_is_an_overlap():
    result = measure.result_from_native(ASSEMBLY, 0.0, 0.0, native(0.0))
    assert (result.distance_mm, result.overlap) == (0.0, True)


def test_the_inclusion_flag_is_an_overlap_and_reports_distance_zero():
    # OCCT reports the distance between the shells when one solid lies inside the other.
    result = measure.result_from_native(ASSEMBLY, 0.0, 0.0, native(3.5, inner=True))
    assert (result.distance_mm, result.overlap) == (0.0, True)


def test_a_touch_below_a_nanometre_is_not_called_an_overlap():
    result = measure.result_from_native(ASSEMBLY, 0.0, 0.0, native(4e-10))
    assert result.overlap is False
    assert result.distance_mm == 4e-10


def test_a_result_that_contradicts_itself_is_refused():
    base = dict(
        parts=("flap", "pad"),
        q=0.0,
        delta_mm=0.0,
        distance_mm=2.0,
        point_on_first_mm=(0.0, 0.0, 0.0),
        point_on_second_mm=(1.0, 0.0, 0.0),
        overlap=False,
    )
    assert measure.PoseMeasurement(**base).distance_mm == 2.0
    with pytest.raises(ValueError, match="overlap"):
        measure.PoseMeasurement(**{**base, "overlap": True})
    with pytest.raises(ValueError, match="overlap"):
        measure.PoseMeasurement(**{**base, "distance_mm": 0.0})


@pytest.mark.parametrize(
    "change",
    [
        {"distance_mm": -1.0, "overlap": False},
        {"distance_mm": math.nan},
        {"distance_mm": math.inf},
        {"distance_mm": 2},
        {"q": math.nan},
        {"q": 1},
        {"delta_mm": math.inf},
        {"point_on_first_mm": (0.0, 0.0)},
        {"point_on_first_mm": (0.0, 0.0, math.nan)},
        {"point_on_second_mm": [1.0, 0.0, 0.0]},
        {"point_on_second_mm": (1, 0, 0)},
        {"overlap": 0},
    ],
)
def test_a_result_with_an_implausible_field_is_refused(change):
    base = dict(
        parts=("flap", "pad"),
        q=0.0,
        delta_mm=0.0,
        distance_mm=2.0,
        point_on_first_mm=(0.0, 0.0, 0.0),
        point_on_second_mm=(1.0, 0.0, 0.0),
        overlap=False,
    )
    with pytest.raises(ValueError):
        measure.PoseMeasurement(**{**base, **change})
