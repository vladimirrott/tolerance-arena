# SPDX-License-Identifier: EUPL-1.2
"""Declared offset bindings, the closed contributor vocabulary and the independent oracle.

Covers MV-02, MV-03, MV-04 and MV-06. No CAD kernel runs here; the native agreement grid is in
``tests/test_variation_native.py``.
"""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tolerance_arena import bindings
from tolerance_arena.bindings import (
    BindingError,
    OffsetBinding,
    Variation,
    angular_play_samples,
    realize,
)
from tolerance_arena.oracle import (
    ANGULAR_PLAY_RANGE_DEG,
    COATING_RANGE_MM,
    ORBIT_GROWTH_RANGE_MM,
    reference_clearance_mm,
)


def test_zero_variation_is_the_b0_fixture():
    variation = Variation()
    assert (variation.coating_mm, variation.orbit_growth_mm, variation.angular_play_deg) == (
        0.0,
        0.0,
        0.0,
    )
    realized = realize(45.0, -1.2, variation)
    assert realized.pin_angle_deg == 45.0
    assert realized.pin_orbit_radius_mm == 40.0
    assert realized.pin_radius_mm == 2.0
    assert realized.obstacle_radius_mm == 2.0
    assert realized.obstacle_placement_radius_mm == pytest.approx(44.8, abs=1e-12)
    assert realized.obstacle_angle_deg == 45.0
    assert realized.cylinder_height_mm == 8.0


def test_the_closed_vocabulary_accepts_only_the_three_contributors():
    assert set(bindings.CONTRIBUTOR_BOUNDS) == {
        "coating_mm",
        "orbit_growth_mm",
        "angular_play_deg",
    }
    variation = Variation.from_mapping({"coating_mm": 0.2, "orbit_growth_mm": -0.15})
    assert variation.coating_mm == 0.2
    assert variation.orbit_growth_mm == -0.15
    with pytest.raises(BindingError, match="unknown"):
        Variation.from_mapping({"gasket_compression_mm": 0.1})


@pytest.mark.parametrize(
    "field, value",
    [
        ("coating_mm", -1e-9),
        ("coating_mm", 0.2000001),
        ("orbit_growth_mm", -0.1500001),
        ("orbit_growth_mm", 0.1500001),
        ("angular_play_deg", -0.5000001),
        ("angular_play_deg", 0.5000001),
        ("coating_mm", math.nan),
        ("orbit_growth_mm", math.inf),
        ("angular_play_deg", -math.inf),
        ("coating_mm", True),
        ("coating_mm", "0.1"),
        ("orbit_growth_mm", None),
    ],
)
def test_out_of_cap_and_non_numeric_contributors_are_rejected(field, value):
    with pytest.raises(ValueError):
        Variation(**{field: value})


def test_realized_contributors_change_the_parameters_used_by_both_paths():
    realized = realize(
        45.0,
        -1.2,
        Variation(coating_mm=0.1, orbit_growth_mm=0.15, angular_play_deg=0.5),
    )
    assert realized.pin_radius_mm == pytest.approx(2.1, abs=1e-12)
    assert realized.obstacle_radius_mm == pytest.approx(2.1, abs=1e-12)
    assert realized.pin_orbit_radius_mm == pytest.approx(40.15, abs=1e-12)
    assert realized.pin_angle_deg == pytest.approx(45.5, abs=1e-12)
    assert realized.obstacle_placement_radius_mm == pytest.approx(44.8, abs=1e-12)


def test_the_realized_transforms_carry_the_offset_and_the_angle():
    realized = realize(45.0, -1.2, Variation(angular_play_deg=0.5))
    pin_centre = realized.pin_transform.apply_point((0.0, 0.0, 4.0))
    obstacle_centre = realized.obstacle_transform.apply_point((0.0, 0.0, 4.0))
    assert pin_centre == pytest.approx(
        (40.0 * math.cos(math.radians(45.5)), 40.0 * math.sin(math.radians(45.5)), 4.0),
        abs=1e-9,
    )
    assert obstacle_centre == pytest.approx(
        (44.8 / math.sqrt(2.0), 44.8 / math.sqrt(2.0), 4.0), abs=1e-9
    )


@pytest.mark.parametrize(
    "angle, offset",
    [(-0.001, 0.0), (90.001, 0.0), (45.0, -1.2001), (45.0, 1.2001)],
)
def test_out_of_fixture_scenarios_are_rejected_before_geometry(angle, offset):
    with pytest.raises(ValueError):
        realize(angle, offset, Variation())


def test_angular_play_may_not_push_the_realized_angle_out_of_the_fixture():
    with pytest.raises(ValueError):
        realize(90.0, 0.0, Variation(angular_play_deg=0.5))
    with pytest.raises(ValueError):
        realize(0.0, 0.0, Variation(angular_play_deg=-0.5))


# --- declared offset bindings ------------------------------------------------------------------


def test_a_binding_converts_its_declared_unit_once():
    binding = OffsetBinding("placement_error", "obstacle_placement_radius_mm", "m", (-1.2, 1.2))
    assert binding.value(0.001) == pytest.approx(1.0, abs=1e-12)
    assert binding.value("0.001") == pytest.approx(1.0, abs=1e-12)


def test_a_binding_rejects_an_out_of_bounds_value_rather_than_clamping():
    binding = OffsetBinding("placement_error", "obstacle_placement_radius_mm", "mm", (-1.2, 1.2))
    with pytest.raises(BindingError):
        binding.value(1.2001)
    with pytest.raises(BindingError):
        binding.value(-1.2001)


@pytest.mark.parametrize(
    "parameter, unit",
    [
        ("obstacle_placement_radius_mm", "deg"),
        ("arm_hinge_angle_deg", "mm"),
        ("obstacle_placement_radius_mm", "furlong"),
        ("obstacle_placement_radius_mm", "rad"),
    ],
)
def test_inconsistent_binding_units_are_rejected(parameter, unit):
    with pytest.raises(BindingError, match="inconsistent"):
        OffsetBinding("b", parameter, unit, (-1.2, 1.2))


def test_an_unknown_binding_parameter_is_rejected():
    with pytest.raises(BindingError, match="unknown parameter"):
        OffsetBinding("b", "unknown_parameter_mm", "mm", (-1.2, 1.2))


@pytest.mark.parametrize(
    "bounds",
    [(1.0, -1.0), (math.nan, 1.0), (0.0, math.inf), (True, 1.0), (0.0, 1.0, 2.0)],
)
def test_bad_binding_bounds_are_rejected(bounds):
    with pytest.raises(BindingError):
        OffsetBinding("b", "obstacle_placement_radius_mm", "mm", bounds)


# --- the oracle takes the same contributors ----------------------------------------------------


def test_the_declared_caps_are_the_issue_values():
    assert COATING_RANGE_MM == (0.0, 0.2)
    assert ORBIT_GROWTH_RANGE_MM == (-0.15, 0.15)
    assert ANGULAR_PLAY_RANGE_DEG == (-0.5, 0.5)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"coating_mm": -0.001},
        {"coating_mm": 0.2001},
        {"orbit_growth_mm": -0.1501},
        {"orbit_growth_mm": 0.1501},
        {"angular_play_deg": -0.5001},
        {"angular_play_deg": 0.5001},
        {"coating_mm": True},
        {"orbit_growth_mm": "0.1"},
        {"angular_play_deg": math.nan},
    ],
)
def test_the_oracle_rejects_out_of_cap_contributors(kwargs):
    with pytest.raises(ValueError):
        reference_clearance_mm(45.0, 0.0, **kwargs)


def test_the_oracle_applies_growth_and_play_to_the_first_principles_geometry():
    expected = (
        math.hypot(
            40.15 * math.cos(math.radians(45.5)) - 44.8 * math.cos(math.pi / 4),
            40.15 * math.sin(math.radians(45.5)) - 44.8 * math.sin(math.pi / 4),
        )
        - 4.0
    )
    assert reference_clearance_mm(
        45.0, -1.2, orbit_growth_mm=0.15, angular_play_deg=0.5
    ) == pytest.approx(expected, abs=1e-12)


def test_the_oracle_rejects_a_realized_angle_outside_the_fixture():
    with pytest.raises(ValueError):
        reference_clearance_mm(90.0, 0.0, angular_play_deg=0.5)


@settings(max_examples=200, deadline=None)
@given(
    q_deg=st.floats(0.0, 90.0),
    delta_mm=st.floats(-1.2, 1.2),
    growth=st.floats(-0.15, 0.15),
    play=st.floats(-0.5, 0.5),
    first=st.floats(0.0, 0.2),
    second=st.floats(0.0, 0.2),
)
def test_property_coating_lowers_the_gap_by_exactly_twice_the_thickness(
    q_deg, delta_mm, growth, play, first, second
):
    # Keep the realized angle inside the fixture so the property isolates the coating.
    if not 0.0 <= q_deg + play <= 90.0:
        return
    common = {"orbit_growth_mm": growth, "angular_play_deg": play}
    gap_first = reference_clearance_mm(q_deg, delta_mm, coating_mm=first, **common)
    gap_second = reference_clearance_mm(q_deg, delta_mm, coating_mm=second, **common)
    assert gap_first - gap_second == pytest.approx(2.0 * (second - first), abs=1e-12)


@settings(max_examples=200, deadline=None)
@given(
    q_deg=st.floats(0.0, 90.0),
    delta_mm=st.floats(-1.2, 1.2),
    growth=st.floats(-0.15, 0.15),
    play=st.floats(-0.5, 0.5),
    thin=st.floats(0.0, 0.2),
    thick=st.floats(0.0, 0.2),
)
def test_property_the_gap_is_non_increasing_as_the_coating_grows(
    q_deg, delta_mm, growth, play, thin, thick
):
    if not 0.0 <= q_deg + play <= 90.0:
        return
    low, high = sorted((thin, thick))
    common = {"orbit_growth_mm": growth, "angular_play_deg": play}
    assert reference_clearance_mm(
        q_deg, delta_mm, coating_mm=low, **common
    ) >= reference_clearance_mm(q_deg, delta_mm, coating_mm=high, **common)


@settings(max_examples=200, deadline=None)
@given(
    q_deg=st.floats(0.0, 90.0),
    first=st.floats(-1.2, 1.2),
    second=st.floats(-1.2, 1.2),
    coating=st.floats(0.0, 0.2),
    growth=st.floats(-0.15, 0.15),
    play=st.floats(-0.5, 0.5),
)
def test_property_the_gap_does_not_decrease_as_the_obstacle_offset_grows(
    q_deg, first, second, coating, growth, play
):
    if not 0.0 <= q_deg + play <= 90.0:
        return
    inner, outer = sorted((first, second))
    common = {
        "coating_mm": coating,
        "orbit_growth_mm": growth,
        "angular_play_deg": play,
    }
    # The physical gap is non-decreasing. Two float evaluations can differ by a few ulps when
    # the offsets are almost equal, so the comparison allows 1e-12 mm of roundoff. This is not
    # the 1e-5 mm kernel tolerance and not an engineering bound.
    assert reference_clearance_mm(q_deg, inner, **common) <= (
        reference_clearance_mm(q_deg, outer, **common) + 1e-12
    )


# --- angular play as a sampled range -----------------------------------------------------------


def test_angular_samples_are_a_nested_fixed_spacing_grid():
    assert angular_play_samples([45.0], 0.0) == (45.0,)
    assert angular_play_samples([45.0], 0.1) == (45.0,)
    assert angular_play_samples([45.0], 0.25) == (44.75, 45.0, 45.25)
    assert angular_play_samples([45.0], 0.5) == (44.5, 44.75, 45.0, 45.25, 45.5)
    assert angular_play_samples([45.0], -0.5) == (44.5, 44.75, 45.0, 45.25, 45.5)
    assert set(angular_play_samples([45.0], 0.25)) <= set(angular_play_samples([45.0], 0.5))


def test_angular_samples_reject_a_range_outside_the_fixture_instead_of_clipping():
    with pytest.raises(ValueError):
        angular_play_samples([0.0], 0.5)
    with pytest.raises(ValueError):
        angular_play_samples([90.0], 0.5)


@settings(max_examples=100, deadline=None)
@given(
    q_deg=st.floats(0.5, 89.5),
    first=st.floats(0.0, 0.5),
    second=st.floats(0.0, 0.5),
)
def test_property_a_wider_angular_play_range_has_a_non_increasing_minimum(q_deg, first, second):
    narrow, wide = sorted((first, second))
    narrow_samples = angular_play_samples([q_deg], narrow)
    wide_samples = angular_play_samples([q_deg], wide)
    assert set(narrow_samples) <= set(wide_samples)
    narrow_gap = min(reference_clearance_mm(angle, -1.2) for angle in narrow_samples)
    wide_gap = min(reference_clearance_mm(angle, -1.2) for angle in wide_samples)
    assert narrow_gap >= wide_gap


def test_angular_samples_reject_bad_play_and_angle_values():
    with pytest.raises(ValueError):
        angular_play_samples([45.0], 0.5001)
    with pytest.raises(ValueError):
        angular_play_samples([95.0], 0.0)
    with pytest.raises(ValueError):
        angular_play_samples([], 0.0)
