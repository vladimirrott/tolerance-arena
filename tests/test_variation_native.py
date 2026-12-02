# SPDX-License-Identifier: EUPL-1.2
"""Real OCCT checks for motion, realized offsets and contributors (MV-01 to MV-07).

Expected values come from first-principles geometry and from the independent oracle, never from
the code under test. Every query measures real B-rep solids.
"""

from __future__ import annotations

import math

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tolerance_arena import bindings, fixture, motion, native, verify
from tolerance_arena.bindings import Variation, realize
from tolerance_arena.oracle import reference_clearance_mm

pytestmark = pytest.mark.native

TOLERANCE_MM = 1e-5


def measure_realized(angle_deg, offset_mm, variation=None):
    realized = realize(angle_deg, offset_mm, variation or Variation())
    pin, obstacle = fixture.build_realized(realized)
    return native.measure_distance(pin, obstacle)


def test_q45_nominal_and_adverse_offsets_measure_2_mm_and_0_8_mm():
    assert measure_realized(45.0, 0.0).distance_mm == pytest.approx(2.0, abs=TOLERANCE_MM)
    assert measure_realized(45.0, -1.2).distance_mm == pytest.approx(0.8, abs=TOLERANCE_MM)


@pytest.mark.parametrize("angle_deg", [0.0, 90.0])
@pytest.mark.parametrize("offset_mm", [0.0, -1.2])
def test_endpoint_poses_match_the_oracle(angle_deg, offset_mm):
    measured = measure_realized(angle_deg, offset_mm).distance_mm
    expected = reference_clearance_mm(angle_deg, offset_mm)
    assert measured == pytest.approx(expected, abs=TOLERANCE_MM)


def test_the_offset_moves_the_realized_obstacle_centre_and_the_measured_gap():
    realized = realize(45.0, -1.2, Variation())
    pin, obstacle = fixture.build_realized(realized)
    centre = obstacle.center()
    assert (centre.X, centre.Y) == pytest.approx(
        (44.8 / math.sqrt(2.0), 44.8 / math.sqrt(2.0)), abs=1e-6
    )
    assert native.measure_distance(pin, obstacle).distance_mm == pytest.approx(
        reference_clearance_mm(45.0, -1.2), abs=TOLERANCE_MM
    )


@pytest.mark.parametrize("thickness", [0.0, 0.05, 0.1, 0.2])
def test_coating_lowers_the_native_gap_by_exactly_twice_the_thickness(thickness):
    base = measure_realized(45.0, 0.0, Variation()).distance_mm
    coated = measure_realized(45.0, 0.0, Variation(coating_mm=thickness)).distance_mm
    assert base - coated == pytest.approx(2.0 * thickness, abs=TOLERANCE_MM)


def test_nested_common_rigid_transforms_leave_the_gap_unchanged():
    variation = Variation(coating_mm=0.1, orbit_growth_mm=-0.1, angular_play_deg=0.25)
    world = motion.translation(100.0, -50.0, 25.0).compose(
        motion.rotation_about_axis((0.0, 0.0, 1.0), 37.0)
    )
    realized = realize(45.0, -1.2, variation)
    pin, obstacle = fixture.build_realized(realized)
    location = fixture.location_of(world)
    moved = native.measure_distance(pin.moved(location), obstacle.moved(location))
    assert moved.distance_mm == pytest.approx(
        reference_clearance_mm(
            45.0,
            -1.2,
            coating_mm=variation.coating_mm,
            orbit_growth_mm=variation.orbit_growth_mm,
            angular_play_deg=variation.angular_play_deg,
        ),
        abs=TOLERANCE_MM,
    )
    assert moved.distance_mm == pytest.approx(
        measure_realized(45.0, -1.2, variation).distance_mm, abs=TOLERANCE_MM
    )


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    angle=st.floats(0.0, 90.0),
    offset=st.floats(-1.2, 1.2),
    coating=st.floats(0.0, 0.2),
    growth=st.floats(-0.15, 0.15),
    play=st.floats(-0.5, 0.5),
    shift=st.tuples(st.floats(-200.0, 200.0), st.floats(-200.0, 200.0), st.floats(-50.0, 50.0)),
    turn=st.floats(-180.0, 180.0),
)
def test_property_common_rigid_transform_and_contributors_match_the_oracle(
    angle, offset, coating, growth, play, shift, turn
):
    if not 0.0 <= angle + play <= 90.0:
        return
    variation = Variation(coating_mm=coating, orbit_growth_mm=growth, angular_play_deg=play)
    world = motion.translation(*shift).compose(motion.rotation_about_axis((0.0, 0.0, 1.0), turn))
    realized = realize(angle, offset, variation)
    pin, obstacle = fixture.build_realized(realized)
    location = fixture.location_of(world)
    measured = native.measure_distance(pin.moved(location), obstacle.moved(location))
    assert measured.distance_mm == pytest.approx(
        reference_clearance_mm(
            angle,
            offset,
            coating_mm=coating,
            orbit_growth_mm=growth,
            angular_play_deg=play,
        ),
        abs=TOLERANCE_MM,
    )


def test_kernel_and_oracle_agree_over_the_contributor_grid():
    checked = 0
    for angle in (0.0, 30.0, 45.0, 60.0, 90.0):
        for offset in (-1.2, 0.0, 1.2):
            for coating in (0.0, 0.1, 0.2):
                for growth in (-0.15, 0.0, 0.15):
                    for play in (-0.5, 0.0, 0.5):
                        if not 0.0 <= angle + play <= 90.0:
                            continue
                        variation = Variation(
                            coating_mm=coating,
                            orbit_growth_mm=growth,
                            angular_play_deg=play,
                        )
                        measured = measure_realized(angle, offset, variation).distance_mm
                        expected = reference_clearance_mm(
                            angle,
                            offset,
                            coating_mm=coating,
                            orbit_growth_mm=growth,
                            angular_play_deg=play,
                        )
                        assert measured == pytest.approx(expected, abs=TOLERANCE_MM)
                        checked += 1
    assert checked == 351


def test_coarse_grid_misses_and_a_grid_with_45_degrees_finds_the_native_failure():
    coarse = verify.sweep([0.0, 30.0, 60.0, 90.0], [-1.2])
    assert coarse.campaign_conclusion == "no_failure_found"
    assert coarse.minimum_measured_distance_mm == pytest.approx(8.0483, abs=2e-3)
    fine = verify.sweep([0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 90.0], [-1.2, 0.0, 1.2])
    assert fine.campaign_conclusion == "failure_found"
    assert fine.violated == 1
    assert fine.minimum_measured_distance_mm == pytest.approx(0.8, abs=TOLERANCE_MM)


def test_the_bindings_module_and_the_oracle_share_the_realized_values():
    variation = Variation(coating_mm=0.05, orbit_growth_mm=0.1, angular_play_deg=-0.25)
    realized = bindings.realize(30.0, 0.7, variation)
    assert realized.pin_angle_deg == pytest.approx(29.75, abs=1e-12)
    assert realized.pin_orbit_radius_mm == pytest.approx(40.1, abs=1e-12)
    assert realized.pin_radius_mm == pytest.approx(2.05, abs=1e-12)
    assert realized.obstacle_radius_mm == pytest.approx(2.05, abs=1e-12)
    assert measure_realized(30.0, 0.7, variation).distance_mm == pytest.approx(
        reference_clearance_mm(
            30.0,
            0.7,
            coating_mm=0.05,
            orbit_growth_mm=0.1,
            angular_play_deg=-0.25,
        ),
        abs=TOLERANCE_MM,
    )


def test_the_fixture_refuses_contributor_geometry_outside_its_caps():
    with pytest.raises(fixture.FixtureError, match="pin radius"):
        fixture.build_pin(45.0, radius_mm=2.3)
    with pytest.raises(fixture.FixtureError, match="pin orbit radius"):
        fixture.build_pin(45.0, orbit_radius_mm=40.2)
    with pytest.raises(fixture.FixtureError, match="obstacle radius"):
        fixture.build_obstacle(0.0, radius_mm=1.9)


def test_the_fixture_refuses_a_non_realized_value_or_a_non_transform():
    with pytest.raises(fixture.FixtureError, match="RealizedFixture"):
        fixture.build_realized("not a realized fixture")
    with pytest.raises(fixture.FixtureError, match="motion.Transform"):
        fixture.location_of("not a transform")
