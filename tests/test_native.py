# SPDX-License-Identifier: EUPL-1.2
"""Real OCCT geometry and distance queries for rotating_pin_v1 (CV-01, CV-02, CV-03, CV-07).

Expected values come from first principles (radius 2 mm, height 8 mm, orbit 40 mm, obstacle at
46 mm and 45 degrees) and from the independent oracle. They are never read back from the code
under test.
"""

from __future__ import annotations

import math

import pytest
from build123d import Align, Cylinder, Face, Location, Plane, Shape, Shell, Solid, Wire
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tolerance_arena import fixture, native
from tolerance_arena.oracle import reference_clearance_mm

pytestmark = pytest.mark.native

TOLERANCE_MM = 1e-5
CYLINDER_VOLUME_MM3 = math.pi * 2.0**2 * 8.0


def centre_xy_of_pin(q_deg: float) -> tuple[float, float]:
    q = math.radians(q_deg)
    return 40.0 * math.cos(q), 40.0 * math.sin(q)


def centre_xy_of_obstacle(delta_mm: float, radius_mm: float = 46.0) -> tuple[float, float]:
    r = radius_mm + delta_mm
    return r * math.cos(math.pi / 4), r * math.sin(math.pi / 4)


# --- CV-01 geometry ---------------------------------------------------------------------------


@pytest.mark.parametrize("q_deg", [0.0, 30.0, 45.0, 90.0])
def test_pin_is_a_valid_cylinder_with_the_stated_size_and_place(q_deg):
    pin = fixture.build_pin(q_deg)
    cx, cy = centre_xy_of_pin(q_deg)
    box = pin.bounding_box()
    assert pin.is_valid
    assert pin.volume == pytest.approx(CYLINDER_VOLUME_MM3, rel=1e-9)
    assert (box.min.Z, box.max.Z) == (pytest.approx(0.0, abs=1e-6), pytest.approx(8.0, abs=1e-6))
    assert box.size.X == pytest.approx(4.0, abs=1e-6)
    assert box.size.Y == pytest.approx(4.0, abs=1e-6)
    assert (pin.center().X, pin.center().Y, pin.center().Z) == pytest.approx(
        (cx, cy, 4.0), abs=1e-6
    )


@pytest.mark.parametrize("delta_mm", [-1.2, 0.0, 1.2])
def test_obstacle_is_a_valid_cylinder_at_polar_radius_46_plus_delta(delta_mm):
    obstacle = fixture.build_obstacle(delta_mm)
    cx, cy = centre_xy_of_obstacle(delta_mm)
    box = obstacle.bounding_box()
    assert obstacle.is_valid
    assert obstacle.volume == pytest.approx(CYLINDER_VOLUME_MM3, rel=1e-9)
    assert (box.min.Z, box.max.Z) == (pytest.approx(0.0, abs=1e-6), pytest.approx(8.0, abs=1e-6))
    assert box.size.X == pytest.approx(4.0, abs=1e-6)
    center = obstacle.center()
    assert (center.X, center.Y, center.Z) == pytest.approx((cx, cy, 4.0), abs=1e-6)


def test_obstacle_honours_a_reviewed_nominal_radius():
    obstacle = fixture.build_obstacle(-1.2, nominal_radius_mm=46.8)
    cx, cy = centre_xy_of_obstacle(-1.2, 46.8)
    assert (obstacle.center().X, obstacle.center().Y) == pytest.approx((cx, cy), abs=1e-6)


def test_both_builders_run_the_validity_check_on_the_solid_they_return(monkeypatch):
    def refuse(solid, **kwargs):
        raise fixture.FixtureError("refused by the test")

    monkeypatch.setattr(fixture, "check_cylinder", refuse)
    with pytest.raises(fixture.FixtureError):
        fixture.build_pin(0.0)
    with pytest.raises(fixture.FixtureError):
        fixture.build_obstacle(0.0)


def test_check_cylinder_rejects_a_solid_that_does_not_match_the_fixture():
    wrong_radius = Cylinder(3.0, 8.0, align=(Align.CENTER, Align.CENTER, Align.MIN))
    wrong_height = Cylinder(2.0, 9.0, align=(Align.CENTER, Align.CENTER, Align.MIN))
    wrong_place = fixture.build_pin(10.0)
    for solid in (wrong_radius, wrong_height, wrong_place):
        with pytest.raises(fixture.FixtureError):
            fixture.check_cylinder(solid, name="pin", center_xy=(40.0, 0.0))
    fixture.check_cylinder(fixture.build_pin(0.0), name="pin", center_xy=(40.0, 0.0))


# --- the fixture refuses input outside its domain ---------------------------------------------


@pytest.mark.parametrize("bad", ["x", None, True, math.nan, math.inf, -0.5, 90.5, 500.0, [45.0]])
def test_build_pin_refuses_an_angle_outside_the_domain(bad):
    with pytest.raises(fixture.FixtureError, match="angle"):
        fixture.build_pin(bad)


@pytest.mark.parametrize("bad", ["x", None, False, math.nan, -math.inf, -1.3, 1.3, 500.0])
def test_build_obstacle_refuses_an_offset_outside_the_domain(bad):
    with pytest.raises(fixture.FixtureError, match="offset"):
        fixture.build_obstacle(bad)


@pytest.mark.parametrize("bad", ["46", None, True, math.nan, 45.9, 47.1, 500.0])
def test_build_obstacle_refuses_a_nominal_radius_outside_the_reviewed_range(bad):
    with pytest.raises(fixture.FixtureError, match="nominal radius"):
        fixture.build_obstacle(0.0, nominal_radius_mm=bad)


def test_the_corners_of_the_fixture_domain_still_build():
    for q_deg in (0.0, 90.0, 45):
        assert fixture.build_pin(q_deg).is_valid
    for delta_mm, radius_mm in [(-1.2, 46.0), (1.2, 47.0), (0, 46.5)]:
        assert fixture.build_obstacle(delta_mm, nominal_radius_mm=radius_mm).is_valid


# --- CV-02 distance ---------------------------------------------------------------------------


def measure(q_deg: float, delta_mm: float) -> native.NativeMeasurement:
    return native.measure_distance(fixture.build_pin(q_deg), fixture.build_obstacle(delta_mm))


def test_nominal_pose_measures_2_mm():
    assert measure(45.0, 0.0).distance_mm == pytest.approx(2.0, abs=TOLERANCE_MM)


def test_adverse_pose_measures_0_8_mm():
    assert measure(45.0, -1.2).distance_mm == pytest.approx(0.8, abs=TOLERANCE_MM)


def test_witness_points_span_the_measured_distance_and_lie_on_the_pin_wall():
    result = measure(45.0, -1.2)
    a, b = result.point_on_first_mm, result.point_on_second_mm
    assert math.dist(a, b) == pytest.approx(result.distance_mm, abs=1e-6)
    cx, cy = centre_xy_of_pin(45.0)
    assert math.hypot(a[0] - cx, a[1] - cy) == pytest.approx(2.0, abs=1e-6)
    assert 0.0 - 1e-6 <= a[2] <= 8.0 + 1e-6


@pytest.mark.parametrize("q_deg", [0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 90.0])
@pytest.mark.parametrize("delta_mm", [-1.2, -0.5, 0.0, 0.7, 1.2])
def test_native_distance_agrees_with_the_oracle(q_deg, delta_mm):
    got = measure(q_deg, delta_mm).distance_mm
    assert got == pytest.approx(reference_clearance_mm(q_deg, delta_mm), abs=TOLERANCE_MM)


def test_native_distance_agrees_with_the_oracle_for_a_reviewed_radius():
    obstacle = fixture.build_obstacle(-1.2, nominal_radius_mm=46.8)
    got = native.measure_distance(fixture.build_pin(45.0), obstacle).distance_mm
    assert got == pytest.approx(1.6, abs=TOLERANCE_MM)


# --- CV-06 failure paths ----------------------------------------------------------------------


def test_an_empty_shape_is_a_failed_query_not_a_distance():
    with pytest.raises(native.NativeQueryError) as raised:
        native.measure_distance(Shape(), fixture.build_obstacle(0.0))
    assert raised.value.reason_code == "empty_shape"


def _open_shell_solid() -> Solid:
    """One circular face wrapped as a Solid: not closed, so not a solid body."""
    return Solid(Shell([Face(Wire.make_circle(2.0, Plane.XY))]))


def _zero_radius_cylinder() -> Solid:
    return Solid.make_cylinder(0.0, 8.0, Plane.XY)


@pytest.mark.parametrize("position", ["first", "second"])
@pytest.mark.parametrize(
    "make_invalid", [_open_shell_solid, _zero_radius_cylinder], ids=["open_shell", "zero_radius"]
)
def test_an_invalid_shape_is_a_failed_query_not_a_distance(make_invalid, position):
    """OCCT answers with a confident number for these shapes.

    Against a radius-2 cylinder centred 6 mm from the origin the raw kernel gives 2 mm and 4 mm
    (tests/test_relations.py). Against ``build_obstacle(0.0)``, used here, it gives 42 mm and 44 mm.
    """
    invalid = make_invalid()
    assert invalid.is_valid is False, "positive control: the kernel itself calls this shape invalid"
    good = fixture.build_obstacle(0.0)
    shapes = (invalid, good) if position == "first" else (good, invalid)
    with pytest.raises(native.NativeQueryError) as raised:
        native.measure_distance(*shapes)
    assert raised.value.reason_code == "invalid_shape"
    assert position in raised.value.detail


def test_a_validity_check_that_raises_is_a_kernel_exception_not_a_crash():
    class Exploding:
        def __bool__(self):
            return True

        @property
        def is_valid(self):
            raise RuntimeError("boom")

    with pytest.raises(native.NativeQueryError) as raised:
        native.measure_distance(Exploding(), fixture.build_obstacle(0.0))
    assert raised.value.reason_code == "kernel_exception"
    assert "first" in raised.value.detail and "boom" in raised.value.detail


def make_fake_kernel(
    *,
    done=True,
    solutions=1,
    value=2.0,
    inner=False,
    perform_error=None,
    performed=None,
    first_point=None,
    second_point=None,
):
    """A stand-in for ``BRepExtrema_DistShapeShape``. ``performed`` defaults to ``done``."""
    flags: list = []

    class FakeKernel:
        seen_flags = flags

        def LoadS1(self, shape):  # noqa: N802 (OCP naming)
            pass

        def LoadS2(self, shape):  # noqa: N802
            pass

        def SetFlag(self, flag):  # noqa: N802
            flags.append(flag)

        def Perform(self, *args):  # noqa: N802
            if perform_error is not None:
                raise perform_error
            return done if performed is None else performed

        def IsDone(self):  # noqa: N802
            return done

        def NbSolution(self):  # noqa: N802
            return solutions

        def Value(self):  # noqa: N802
            return value

        def InnerSolution(self):  # noqa: N802
            return inner

        def PointOnShape1(self, index):  # noqa: N802
            return first_point or _Point(0.0, 0.0, 0.0)

        def PointOnShape2(self, index):  # noqa: N802
            return second_point or _Point(value if math.isfinite(value) else 0.0, 0.0, 0.0)

    return FakeKernel


class _Point:
    def __init__(self, x, y, z):
        self._xyz = (x, y, z)

    def X(self):  # noqa: N802
        return self._xyz[0]

    def Y(self):  # noqa: N802
        return self._xyz[1]

    def Z(self):  # noqa: N802
        return self._xyz[2]


@pytest.mark.parametrize(
    "fake_kwargs, reason",
    [
        ({"done": False}, "kernel_not_done"),
        ({"perform_error": RuntimeError("boom")}, "kernel_exception"),
        ({"solutions": 0}, "kernel_no_solution"),
        ({"value": math.nan}, "kernel_non_finite"),
        ({"value": math.inf}, "kernel_non_finite"),
        ({"value": -0.001}, "kernel_negative_distance"),
    ],
)
def test_every_kernel_failure_mode_raises_with_a_reason_code(monkeypatch, fake_kwargs, reason):
    monkeypatch.setattr(native, "BRepExtrema_DistShapeShape", make_fake_kernel(**fake_kwargs))
    with pytest.raises(native.NativeQueryError) as raised:
        measure(45.0, 0.0)
    assert raised.value.reason_code == reason


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("which", ["first_point", "second_point"])
@pytest.mark.parametrize("axis", [0, 1, 2])
def test_a_non_finite_witness_point_is_a_failed_query(monkeypatch, which, bad, axis):
    xyz = [0.0, 0.0, 0.0]
    xyz[axis] = bad
    fake = make_fake_kernel(**{which: _Point(*xyz)})
    monkeypatch.setattr(native, "BRepExtrema_DistShapeShape", fake)
    with pytest.raises(native.NativeQueryError) as raised:
        measure(45.0, 0.0)
    assert raised.value.reason_code == "kernel_non_finite"
    assert "witness point" in raised.value.detail


@pytest.mark.parametrize("performed, done", [(False, True), (True, False)])
def test_perform_and_is_done_must_both_say_yes(monkeypatch, performed, done):
    fake = make_fake_kernel(performed=performed, done=done)
    monkeypatch.setattr(native, "BRepExtrema_DistShapeShape", fake)
    with pytest.raises(native.NativeQueryError) as raised:
        measure(45.0, 0.0)
    assert raised.value.reason_code == "kernel_not_done"


def test_the_solution_count_of_the_kernel_reaches_the_measurement(monkeypatch):
    monkeypatch.setattr(native, "BRepExtrema_DistShapeShape", make_fake_kernel(solutions=3))
    assert measure(45.0, 0.0).solution_count == 3


def test_an_empty_second_shape_is_a_failed_query_that_names_the_shape():
    with pytest.raises(native.NativeQueryError) as raised:
        native.measure_distance(fixture.build_obstacle(0.0), Shape())
    assert raised.value.reason_code == "empty_shape" and "second" in raised.value.detail


def test_the_fake_kernel_returns_a_measurement_when_nothing_fails(monkeypatch):
    # Positive control: the failure tests above stand in front of a path that can succeed.
    monkeypatch.setattr(native, "BRepExtrema_DistShapeShape", make_fake_kernel(value=2.5))
    result = measure(45.0, 0.0)
    assert result.distance_mm == 2.5
    assert result.inner_solution is False


# --- CV-07 rigid transforms -------------------------------------------------------------------


def moved_pair(q_deg: float, delta_mm: float, location: Location) -> tuple[Solid, Solid]:
    return (
        fixture.build_pin(q_deg).moved(location),
        fixture.build_obstacle(delta_mm).moved(location),
    )


@pytest.mark.parametrize(
    "location",
    [
        Location((100.0, -50.0, 25.0)),
        Location((0.0, 0.0, 0.0), (90.0, 0.0, 0.0)),
        Location((0.0, 0.0, 0.0), (37.0, 12.0, -81.0)),
        Location((-12.5, 300.0, 7.0), (200.0, 33.0, 115.0)),
    ],
)
@pytest.mark.parametrize("q_deg, delta_mm", [(45.0, -1.2), (45.0, 0.0), (20.0, 0.6)])
def test_a_common_rigid_transform_does_not_change_the_distance(location, q_deg, delta_mm):
    before = measure(q_deg, delta_mm).distance_mm
    pin, obstacle = moved_pair(q_deg, delta_mm, location)
    after = native.measure_distance(pin, obstacle).distance_mm
    assert after == pytest.approx(before, abs=TOLERANCE_MM)
    assert after == pytest.approx(reference_clearance_mm(q_deg, delta_mm), abs=TOLERANCE_MM)


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    q_deg=st.floats(0.0, 90.0),
    delta_mm=st.floats(-1.2, 1.2),
    shift=st.tuples(*[st.floats(-250.0, 250.0)] * 3),
    turn=st.tuples(*[st.floats(0.0, 360.0)] * 3),
)
def test_property_native_distance_equals_the_oracle_under_any_rigid_transform(
    q_deg, delta_mm, shift, turn
):
    pin, obstacle = moved_pair(q_deg, delta_mm, Location(shift, turn))
    got = native.measure_distance(pin, obstacle).distance_mm
    assert got == pytest.approx(reference_clearance_mm(q_deg, delta_mm), abs=TOLERANCE_MM)


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    q_deg=st.floats(0.0, 90.0),
    first=st.floats(-1.2, 1.2),
    second=st.floats(-1.2, 1.2),
)
def test_property_the_native_gap_never_shrinks_when_the_obstacle_moves_outward(
    q_deg, first, second
):
    inner, outer = sorted((first, second))
    assert measure(q_deg, inner).distance_mm <= measure(q_deg, outer).distance_mm


def test_the_kernel_is_asked_for_the_minimum_distance(monkeypatch):
    fake = make_fake_kernel(value=2.5)
    monkeypatch.setattr(native, "BRepExtrema_DistShapeShape", fake)
    measure(45.0, 0.0)
    assert fake.seen_flags == [native.Extrema_ExtFlag.Extrema_ExtFlag_MIN]


def test_the_kernel_inclusion_flag_reaches_the_measurement(monkeypatch):
    monkeypatch.setattr(native, "BRepExtrema_DistShapeShape", make_fake_kernel(inner=True))
    assert measure(45.0, 0.0).inner_solution is True


class _Tampered:
    """A real solid with one attribute overridden, to reach guards a real solid never trips."""

    def __init__(self, solid, **overrides):
        self._solid, self._overrides = solid, overrides

    def __getattr__(self, name):
        return self._overrides[name] if name in self._overrides else getattr(self._solid, name)


@pytest.mark.parametrize("override", [{"is_valid": False}, {"volume": 1.0e6}])
def test_check_cylinder_rejects_an_invalid_solid_or_a_wrong_volume(override):
    tampered = _Tampered(fixture.build_pin(0.0), **override)
    with pytest.raises(fixture.FixtureError):
        fixture.check_cylinder(tampered, name="pin", center_xy=(40.0, 0.0))
