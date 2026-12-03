# SPDX-License-Identifier: EUPL-1.2
"""The prose-built spec against the real OCCT kernel (issue 23, FP-04).

First-principles expectations: two cylinders, radius from the spec, height from the spec, pin
centre on the orbit radius at zero pin angle, obstacle centre at the polar placement. The
measurement is read from the built solids, never from the spec alone.
"""

from __future__ import annotations

import math

import pytest
from build123d import Location, Plane, Solid
from test_prose_fixture import FULL_DESCRIPTION, full_proposal

from tolerance_arena import models, prose_fixture

pytestmark = pytest.mark.native


def built_spec() -> models.MechanismSpec:
    built = prose_fixture.build_spec(full_proposal(), FULL_DESCRIPTION)
    assert isinstance(built, prose_fixture.BuiltSpec), built
    return built.spec


def test_the_real_solids_measure_the_spec_within_one_micrometre():
    spec = built_spec()
    measured = prose_fixture.measure_spec(spec)
    p = spec.geometry.parameters
    assert measured.pin_radius_mm == pytest.approx(p.pin_radius_mm, abs=1e-6)
    assert measured.pin_orbit_radius_mm == pytest.approx(p.pin_orbit_radius_mm, abs=1e-6)
    assert measured.obstacle_radius_mm == pytest.approx(p.obstacle_radius_mm, abs=1e-6)
    assert measured.cylinder_height_mm == pytest.approx(p.cylinder_height_mm, abs=1e-6)
    assert measured.obstacle_placement_radius_mm == pytest.approx(
        p.obstacle_placement_radius_mm, abs=1e-6
    )
    assert measured.obstacle_placement_angle_deg == pytest.approx(
        p.obstacle_placement_angle_deg, abs=1e-6
    )
    assert all(check.ok for check in prose_fixture.check_measured(spec, measured))


def test_a_wrong_solid_is_refused_by_the_tolerance():
    spec = built_spec()
    p = spec.geometry.parameters

    def wrong(spec: models.MechanismSpec) -> tuple[Solid, Solid]:
        pin = Solid.make_cylinder(p.pin_radius_mm + 0.01, p.cylinder_height_mm, Plane.XY).moved(
            Location((p.pin_orbit_radius_mm, 0, 0))
        )
        _, obstacle = prose_fixture.build_solids(spec)
        return pin, obstacle

    built = prose_fixture.build_spec(full_proposal(), FULL_DESCRIPTION)
    assert isinstance(built, prose_fixture.BuiltSpec)
    echo = prose_fixture.build_echo(
        FULL_DESCRIPTION,
        built.spec,
        built.quotes,
        prose_fixture.measure_spec(spec, builder=wrong),
    )
    assert isinstance(echo, prose_fixture.Refusal)
    assert echo.code == "built_value_mismatch"
    assert "pin_radius_mm" in echo.reasons[0]


def test_the_complete_example_produces_an_echo_with_the_measured_dimensions():
    built = prose_fixture.build_spec(full_proposal(), FULL_DESCRIPTION)
    assert isinstance(built, prose_fixture.BuiltSpec)
    echo = prose_fixture.fixture_echo(FULL_DESCRIPTION, propose=lambda _: full_proposal())
    assert isinstance(echo, prose_fixture.Echo)
    rows = {row.field: row for row in echo.rows}
    assert rows["pin_radius_mm"].measured_value == pytest.approx(2.0, abs=1e-6)
    assert rows["pin_orbit_radius_mm"].measured_value == pytest.approx(40.0, abs=1e-6)
    assert rows["obstacle_radius_mm"].measured_value == pytest.approx(2.0, abs=1e-6)
    assert rows["cylinder_height_mm"].measured_value == pytest.approx(8.0, abs=1e-6)
    assert rows["obstacle_placement_radius_mm"].measured_value == pytest.approx(46.0, abs=1e-6)
    assert rows["obstacle_placement_angle_deg"].measured_value == pytest.approx(45.0, abs=1e-6)
    assert "clearance verification: not run" in prose_fixture.format_echo(echo)
    assert len(echo.hash) == 12


def test_the_measured_pin_angle_does_not_change_the_orbit_radius():
    spec = built_spec()
    measured = prose_fixture.measure_spec(spec)
    assert measured.pin_orbit_radius_mm == pytest.approx(40.0, abs=1e-6)
    assert math.isfinite(measured.obstacle_placement_angle_deg)
