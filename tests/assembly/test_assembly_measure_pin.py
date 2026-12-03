"""``assembly.measure`` reproduces the rotating pin measurement of ``verify.measure_scenario``.

The assembly is built from the fixture solids (``fixture.build_pin`` and ``fixture.build_obstacle``
at their nominal pose): a revolute joint about +Z through the origin carries the pin, and a
deviation along the 45 degree direction moves the obstacle. For every pose the assembly distance
has to equal the distance the existing pipeline measures for the same angle and offset, within
1e-6 mm. ``test_the_pose_grid_table`` prints the table (run with ``-s``).
"""

from __future__ import annotations

import math
import multiprocessing

import pytest

from tolerance_arena import fixture, oracle, verify, worker
from tolerance_arena.assembly import measure
from tolerance_arena.assembly import types as t

pytestmark = pytest.mark.native

TOLERANCE_MM = 1e-6
LIMITS = worker.WorkerLimits(startup_timeout_s=180.0, deadline_s=10.0)
ANGLES_DEG = tuple(float(angle) for angle in range(0, 91, 10))
OFFSETS_MM = (-1.2, -0.72, -0.24, 0.24, 0.72, 1.2)
GRID = [(angle, offset) for angle in ANGLES_DEG for offset in OFFSETS_MM]


def pin_assembly() -> t.Assembly:
    direction = (math.cos(math.radians(45.0)), math.sin(math.radians(45.0)), 0.0)
    return t.Assembly(
        id="rotating_pin_v1",
        parts={"pin": fixture.build_pin(0.0), "obstacle": fixture.build_obstacle(0.0)},
        joint=t.JointSpec(
            id="arm",
            kind="revolute",
            fixed_part="obstacle",
            moving_part="pin",
            axis=(0.0, 0.0, 1.0),
            origin_mm=(0.0, 0.0, 0.0),
            range=oracle.ANGLE_RANGE_DEG,
        ),
        deviation=t.DeviationSpec(
            id="obstacle_offset",
            part="obstacle",
            direction=direction,
            range_mm=oracle.OFFSET_RANGE_MM,
        ),
        requirement=t.RequirementSpec(
            id="clearance", type="minimum_clearance", parts=("pin", "obstacle"), minimum_mm=1.5
        ),
        source="rotating_pin_v1 solids from fixture.py",
    )


@pytest.fixture(scope="module")
def meter():
    before = {child.pid for child in multiprocessing.active_children()}
    instance = measure.PoseMeter(pin_assembly(), limits=LIMITS)
    yield instance
    instance.close()
    left = {child.pid for child in multiprocessing.active_children()} - before
    assert not left, f"the module left worker processes running: {sorted(left)}"


def reference(angle_deg: float, offset_mm: float):
    return verify.measure_scenario(verify.Scenario(angle_deg=angle_deg, offset_mm=offset_mm))


def test_the_headline_pose_matches_the_existing_measurement(meter):
    got = meter.measure(45.0, -1.2)
    want = reference(45.0, -1.2)
    assert got.distance_mm == pytest.approx(want.distance_mm, abs=TOLERANCE_MM)
    assert got.overlap is False
    assert got.parts == ("pin", "obstacle")
    assert (got.q, got.delta_mm) == (45.0, -1.2)


def test_the_headline_pose_also_matches_the_closed_form(meter):
    got = meter.measure(45.0, -1.2)
    assert got.distance_mm == pytest.approx(
        oracle.reference_clearance_mm(45.0, -1.2), abs=TOLERANCE_MM
    )


def test_the_grid_has_at_least_fifty_poses():
    assert len(GRID) >= 50


def test_every_pose_of_the_grid_matches_the_existing_measurement(meter):
    worst = 0.0
    for angle, offset in GRID:
        got = meter.measure(angle, offset)
        want = reference(angle, offset)
        worst = max(worst, abs(got.distance_mm - want.distance_mm))
        assert got.distance_mm == pytest.approx(want.distance_mm, abs=TOLERANCE_MM), (angle, offset)
    assert worst <= TOLERANCE_MM


def test_the_witness_points_span_the_reported_distance_and_match_in_plan(meter):
    for angle, offset in ((0.0, 0.0), (45.0, -1.2), (90.0, 1.2), (30.0, 0.72)):
        got = meter.measure(angle, offset)
        want = reference(angle, offset)
        span = math.dist(got.point_on_first_mm, got.point_on_second_mm)
        assert span == pytest.approx(got.distance_mm, abs=TOLERANCE_MM)
        # The two cylinders share their height, so the nearest points form a line along z: the
        # plan position is the unique part of a witness point.
        assert got.point_on_first_mm[:2] == pytest.approx(want.point_on_first_mm[:2], abs=1e-6)
        assert got.point_on_second_mm[:2] == pytest.approx(want.point_on_second_mm[:2], abs=1e-6)


def test_the_pose_grid_table(meter, capsys):
    rows = []
    for angle, offset in GRID:
        got = meter.measure(angle, offset).distance_mm
        want = reference(angle, offset).distance_mm
        closed = oracle.reference_clearance_mm(angle, offset)
        rows.append((angle, offset, got, want, got - want, closed))
    with capsys.disabled():
        print()
        print("angle_deg offset_mm  assembly_mm      verify_mm        difference_mm    oracle_mm")
        for angle, offset, got, want, diff, closed in rows:
            print(
                f"{angle:9.1f} {offset:9.2f} {got:15.9f} {want:15.9f} {diff:+16.3e} {closed:15.9f}"
            )
        worst = max(abs(row[4]) for row in rows)
        print(f"{len(rows)} poses, largest |assembly - verify| = {worst:.3e} mm")
    assert len(rows) >= 50
    assert max(abs(row[4]) for row in rows) <= TOLERANCE_MM
