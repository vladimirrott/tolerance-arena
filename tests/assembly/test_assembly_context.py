# SPDX-License-Identifier: EUPL-1.2
"""The assembly context and scenario: the declared domain, refusal without clamping (AP-03)."""

from __future__ import annotations

import math

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pipeline_helpers import make_assembly, make_context

from tolerance_arena import verify as v
from tolerance_arena.assembly.context import AssemblyContext, AssemblyScenario


def test_the_context_reads_pair_requirement_ranges_and_unit_from_the_assembly() -> None:
    context = make_context(q_range=(0.0, 120.0), delta_range=(-2.0, 0.5), minimum_mm=2.5)
    assert context.pair == ("arm", "post")
    assert context.minimum_mm == 2.5
    assert (context.q_range, context.delta_range) == ((0.0, 120.0), (-2.0, 0.5))
    assert (context.joint_kind, context.joint_unit) == ("revolute", "deg")
    prismatic = make_context(kind="prismatic", q_range=(0.0, 50.0))
    assert (prismatic.joint_kind, prismatic.joint_unit) == ("prismatic", "mm")
    assert context.requirement_text() == "arm-post gap >= 2.5 mm"
    assert context.settings().minimum_clearance_mm == 2.5


def test_the_context_refuses_what_is_not_an_assembly() -> None:
    with pytest.raises(v.InvalidScenario, match="Assembly"):
        AssemblyContext.from_assembly(object())  # type: ignore[arg-type]


def test_a_scenario_inside_the_ranges_is_built_with_float_values_and_the_two_aliases() -> None:
    scenario = make_context().scenario(45, 0)
    assert (scenario.q, scenario.delta_mm) == (45.0, 0.0)
    assert type(scenario.q) is float and type(scenario.delta_mm) is float
    assert (scenario.angle_deg, scenario.offset_mm) == (45.0, 0.0)


@pytest.mark.parametrize(
    ("q", "delta"),
    [
        (-0.001, 0.0),
        (90.001, 0.0),
        (45.0, -1.2001),
        (45.0, 1.2001),
        (math.nan, 0.0),
        (45.0, math.inf),
        (True, 0.0),
        (45.0, False),
        ("45", 0.0),
        (None, 0.0),
    ],
)
def test_a_scenario_outside_the_ranges_or_not_a_plain_number_is_refused(
    q: object, delta: object
) -> None:
    with pytest.raises(v.InvalidScenario):
        make_context().scenario(q, delta)


def test_the_range_ends_are_inside_and_a_wide_range_is_not_the_pin_range() -> None:
    context = make_context(q_range=(0.0, 200.0), delta_range=(-5.0, 5.0))
    assert context.scenario(200.0, -5.0).q == 200.0
    assert context.scenario(0.0, 5.0).delta_mm == 5.0
    with pytest.raises(v.InvalidScenario):
        context.scenario(200.001, 0.0)
    with pytest.raises(v.InvalidScenario):
        v.validate_scenario(100.0, 0.0)  # the pin domain is unchanged in the same process


def test_a_scenario_built_around_the_context_is_refused_when_it_is_checked() -> None:
    context = make_context()
    forged = AssemblyScenario.model_construct(q=500.0, delta_mm=0.0)
    with pytest.raises(v.InvalidScenario):
        context.check(forged)
    with pytest.raises(v.InvalidScenario):
        context.check((10.0, 0.0))
    assert context.contains(forged) is False
    assert context.contains(context.scenario(10.0, 0.0)) is True
    assert context.check(context.scenario(10.0, 0.0)).q == 10.0


def test_the_scenario_is_frozen_strict_and_closed() -> None:
    scenario = make_context().scenario(10.0, 0.0)
    with pytest.raises(Exception):  # noqa: B017, PT011 - pydantic frozen error
        scenario.q = 20.0  # type: ignore[misc]
    with pytest.raises(Exception):  # noqa: B017, PT011
        AssemblyScenario(q=1.0, delta_mm=0.0, extra=1)  # type: ignore[call-arg]
    with pytest.raises(Exception):  # noqa: B017, PT011
        AssemblyScenario(q=math.nan, delta_mm=0.0)


def test_the_document_names_the_joint_deviation_and_requirement() -> None:
    document = make_context().document()
    assert document["assembly_id"] == "stub-assembly"
    assert document["joint"] == {
        "id": "hinge",
        "kind": "revolute",
        "unit": "deg",
        "range": [0.0, 90.0],
    }
    assert document["deviation"] == {"id": "shift", "range_mm": [-1.2, 1.2]}
    assert document["requirement"] == {
        "id": "gap",
        "type": "minimum_clearance",
        "parts": ["arm", "post"],
        "minimum_mm": 1.5,
    }


@given(
    st.floats(allow_nan=True, allow_infinity=True, width=32),
    st.floats(allow_nan=True, allow_infinity=True, width=32),
)
def test_property_a_value_outside_the_declared_range_is_refused_never_clamped(
    q: float, delta: float
) -> None:
    context = make_assembly_context()
    inside = (
        math.isfinite(q)
        and math.isfinite(delta)
        and context.q_range[0] <= q <= context.q_range[1]
        and context.delta_range[0] <= delta <= context.delta_range[1]
    )
    if inside:
        scenario = context.scenario(q, delta)
        assert (scenario.q, scenario.delta_mm) == (q, delta)
    else:
        with pytest.raises(v.InvalidScenario):
            context.scenario(q, delta)


def make_assembly_context() -> AssemblyContext:
    return AssemblyContext.from_assembly(
        make_assembly(q_range=(10.0, 80.0), delta_range=(-1.0, 2.0))
    )


def test_a_non_finite_value_is_refused_as_non_finite_and_another_type_by_name() -> None:
    for bad in (math.nan, math.inf, -math.inf):
        with pytest.raises(v.InvalidScenario, match="must be finite"):
            make_context().scenario(bad, 0.0)
        with pytest.raises(v.InvalidScenario, match="must be finite"):
            make_context().scenario(10.0, bad)
    with pytest.raises(v.InvalidScenario, match="expected an AssemblyScenario, got tuple"):
        make_context().check((10.0, 0.0))
