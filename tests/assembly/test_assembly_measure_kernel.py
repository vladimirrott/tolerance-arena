"""``assembly.measure`` against the real kernel: closed forms, hand-computed poses and failures.

Every reference value is worked out without the kernel. A block that slides along a prismatic axis
toward a cylinder has the closed-form distance of a box and a cylinder: the two are products of a
plane figure and an interval, so the squared distance is the sum of the squared plane gap
(rectangle to disc) and the squared gap of the height intervals. The revolute poses are worked out
by hand in the comments. The failure tests inject a fault into the real child process.
"""

from __future__ import annotations

import functools
import gc
import math
import multiprocessing
import os
import time

import pose_measure_targets as injected
import pytest
from build123d import Compound, Location, Plane, Shape, Solid

from tolerance_arena import fixture, motion, native, worker
from tolerance_arena.assembly import measure, pose
from tolerance_arena.assembly import types as t
from tolerance_arena.kernel_types import NativeQueryError

pytestmark = pytest.mark.native

TOLERANCE_MM = 1e-6
LIMITS = worker.WorkerLimits(startup_timeout_s=180.0, deadline_s=10.0)
THIRD = 1.0 / 3.0


def cylinder(radius: float, height: float, x: float = 0.0, y: float = 0.0, z: float = 0.0):
    return Solid.make_cylinder(radius, height, Plane.XY).moved(Location((x, y, z)))


def box(size: tuple[float, float, float], corner: tuple[float, float, float]):
    return Solid.make_box(*size).moved(Location(corner))


@pytest.fixture
def no_stray_children():
    before = {child.pid for child in multiprocessing.active_children()}
    yield
    left = {child.pid for child in multiprocessing.active_children()} - before
    assert not left, f"a test left worker processes running: {sorted(left)}"


def module_meter(assembly):
    before = {child.pid for child in multiprocessing.active_children()}
    instance = measure.PoseMeter(assembly, limits=LIMITS)
    yield instance
    instance.close()
    left = {child.pid for child in multiprocessing.active_children()} - before
    assert not left, f"the module left worker processes running: {sorted(left)}"


# --- a prismatic block that slides toward a cylinder -------------------------------------------

AXIS = (-2.0 * THIRD, -THIRD, -2.0 * THIRD)  # a unit vector in no coordinate plane
BLOCK_SIZE = (10.0, 6.0, 4.0)
BLOCK_CENTER = (16.0, 8.0, 17.0)  # at q = 24 the centre is (0, 0, 1)
POST_RADIUS = 3.0
POST_HEIGHT = 10.0
DEVIATION = (0.0, 0.6, 0.8)  # the post moves by delta along this direction


def block_assembly() -> t.Assembly:
    corner = tuple(c - s / 2.0 for c, s in zip(BLOCK_CENTER, BLOCK_SIZE, strict=True))
    return t.Assembly(
        id="block_and_post",
        parts={
            "block": box(BLOCK_SIZE, corner),
            "post": cylinder(POST_RADIUS, POST_HEIGHT),
        },
        joint=t.JointSpec(
            id="slide",
            kind="prismatic",
            fixed_part="post",
            moving_part="block",
            axis=AXIS,
            origin_mm=(0.0, 0.0, 0.0),
            range=(0.0, 30.0),
        ),
        deviation=t.DeviationSpec(
            id="post_shift", part="post", direction=DEVIATION, range_mm=(-5.0, 5.0)
        ),
        requirement=t.RequirementSpec(
            id="clearance", type="minimum_clearance", parts=("block", "post"), minimum_mm=1.5
        ),
        source="test solids",
    )


def interval_gap(low_a: float, high_a: float, low_b: float, high_b: float) -> float:
    return max(low_a - high_b, low_b - high_a, 0.0)


def block_and_post_distance(q: float, delta: float) -> float:
    """The distance of the block and the post, from the placement rule and no kernel."""
    cx, cy, cz = (c + q * a for c, a in zip(BLOCK_CENTER, AXIS, strict=True))
    half_x, half_y, half_z = (s / 2.0 for s in BLOCK_SIZE)
    post_x, post_y = 0.0, delta * DEVIATION[1]
    post_low = delta * DEVIATION[2]
    # Rectangle against a disc: the distance from the disc centre to the rectangle, less the radius.
    dx = interval_gap(cx - half_x, cx + half_x, post_x, post_x)
    dy = interval_gap(cy - half_y, cy + half_y, post_y, post_y)
    plan_gap = max(math.hypot(dx, dy) - POST_RADIUS, 0.0)
    height_gap = interval_gap(cz - half_z, cz + half_z, post_low, post_low + POST_HEIGHT)
    return math.hypot(plan_gap, height_gap)


@pytest.fixture(scope="module")
def block_meter():
    yield from module_meter(block_assembly())


# 61 poses with a gap (q up to 12 mm leaves 0.16 mm), then 7 poses where the block reaches the post.
APPROACH = [round(0.2 * step, 10) for step in range(61)]
CONTACT = [12.5, 13.0, 16.0, 20.0, 24.0, 26.0, 28.0]
SLIDE_GRID = APPROACH + CONTACT


def test_the_slide_grid_has_at_least_fifty_poses_with_a_gap():
    assert len(APPROACH) >= 50
    assert all(block_and_post_distance(q, 0.0) > 0.0 for q in APPROACH)
    assert all(block_and_post_distance(q, 0.0) == 0.0 for q in CONTACT)


def test_a_sliding_block_matches_the_closed_form_on_sixty_eight_poses(block_meter):
    results = [(q, block_meter.measure(q, 0.0)) for q in SLIDE_GRID]
    assert len(results) == 68
    for q, got in results:
        assert got.distance_mm == pytest.approx(
            block_and_post_distance(q, 0.0), abs=TOLERANCE_MM
        ), q
    assert [got.overlap for q, got in results if q in APPROACH] == [False] * 61
    assert [got.overlap for q, got in results if q in CONTACT] == [True] * 7


def test_an_overlapping_slide_reports_distance_zero_and_the_flag(block_meter):
    got = block_meter.measure(24.0, 0.0)
    assert block_and_post_distance(24.0, 0.0) == 0.0
    assert (got.distance_mm, got.overlap) == (0.0, True)
    assert block_meter.measure(0.0, 0.0).overlap is False


def test_a_deviation_along_an_off_axis_direction_matches_the_closed_form(block_meter):
    poses = [
        (q, delta)
        for q in (0.0, 4.0, 8.0, 12.0, 16.0, 20.0)
        for delta in (-5.0, -2.5, 0.0, 2.5, 5.0)
    ]
    assert len(poses) >= 30
    for q, delta in poses:
        got = block_meter.measure(q, delta)
        want = block_and_post_distance(q, delta)
        assert got.distance_mm == pytest.approx(want, abs=TOLERANCE_MM), (q, delta)


def test_the_witness_points_of_a_slide_lie_on_the_solids(block_meter):
    q, delta = 6.0, 2.5
    got = block_meter.measure(q, delta)
    assert math.dist(got.point_on_first_mm, got.point_on_second_mm) == pytest.approx(
        got.distance_mm, abs=TOLERANCE_MM
    )
    # the post witness stays on its cylinder wall or end faces, shifted by the deviation
    px, py, pz = got.point_on_second_mm
    on_wall = math.hypot(px, py - delta * DEVIATION[1]) == pytest.approx(POST_RADIUS, abs=1e-6)
    low = delta * DEVIATION[2]
    on_end = abs(pz - low) < 1e-6 or abs(pz - (low + POST_HEIGHT)) < 1e-6
    assert on_wall or on_end
    # the block witness stays inside the placed block
    center = [c + q * a for c, a in zip(BLOCK_CENTER, AXIS, strict=True)]
    for value, mid, size in zip(got.point_on_first_mm, center, BLOCK_SIZE, strict=True):
        assert abs(value - mid) <= size / 2.0 + 1e-6


def test_the_slide_table(block_meter, capsys):
    rows = []
    for q in SLIDE_GRID:
        got = block_meter.measure(q, 0.0)
        want = block_and_post_distance(q, 0.0)
        rows.append((q, got.distance_mm, want, got.distance_mm - want, got.overlap))
    with capsys.disabled():
        print()
        print("q_mm    kernel_mm        closed_form_mm   difference_mm    overlap")
        for q, got, want, diff, overlap in rows:
            print(f"{q:5.1f} {got:16.9f} {want:16.9f} {diff:+16.3e}    {overlap}")
        print(f"{len(rows)} poses, largest |difference| = {max(abs(r[3]) for r in rows):.3e} mm")
    assert max(abs(row[3]) for row in rows) <= TOLERANCE_MM


# --- a hinge worked out by hand ----------------------------------------------------------------
#
# The swing cylinder (radius 2) starts 20 mm from the hinge axis, which is +Z through (10, 0, 0).
# The post cylinder (radius 2) stands at (10, 35). Both are 8 mm high from z = 0, so the nearest
# points share their plan position and only x and y are compared.


def hinge_assembly() -> t.Assembly:
    return t.Assembly(
        id="hinge",
        parts={"swing": cylinder(2.0, 8.0, x=30.0), "post": cylinder(2.0, 8.0, x=10.0, y=35.0)},
        joint=t.JointSpec(
            id="pivot",
            kind="revolute",
            fixed_part="post",
            moving_part="swing",
            axis=(0.0, 0.0, 1.0),
            origin_mm=(10.0, 0.0, 0.0),
            range=(-90.0, 90.0),
        ),
        deviation=t.DeviationSpec(
            id="swing_shift", part="swing", direction=(1.0, 0.0, 0.0), range_mm=(-5.0, 5.0)
        ),
        requirement=t.RequirementSpec(
            id="clearance", type="minimum_clearance", parts=("swing", "post"), minimum_mm=1.5
        ),
        source="test solids",
    )


@pytest.fixture(scope="module")
def hinge_meter():
    yield from module_meter(hinge_assembly())


def test_a_quarter_turn_about_an_axis_that_misses_the_origin(hinge_meter):
    # q = 90: the swing centre (30, 0) is (20, 0) from the axis and turns to (0, 20) from it, so it
    # stands at (10, 20). The post is at (10, 35): the centres are 15 apart and the gap is 15 - 4.
    # A turn about the origin instead would put the swing at (0, 30) and give 7.18.
    got = hinge_meter.measure(90.0, 0.0)
    assert hinge_meter.supervisor.pid not in (None, os.getpid()), "the query runs in a child"
    assert got.distance_mm == pytest.approx(11.0, abs=TOLERANCE_MM)
    assert got.point_on_first_mm[:2] == pytest.approx((10.0, 22.0), abs=1e-6)
    assert got.point_on_second_mm[:2] == pytest.approx((10.0, 33.0), abs=1e-6)


def test_a_negative_joint_coordinate_turns_the_other_way_in_the_kernel(hinge_meter):
    # q = -90 puts the swing at (10, -20): 55 from the post, a gap of 51. The wrong sign would
    # give 11.
    got = hinge_meter.measure(-90.0, 0.0)
    assert got.distance_mm == pytest.approx(51.0, abs=TOLERANCE_MM)
    assert got.point_on_first_mm[:2] == pytest.approx((10.0, -18.0), abs=1e-6)
    assert got.point_on_second_mm[:2] == pytest.approx((10.0, 33.0), abs=1e-6)


def test_a_deviation_on_the_moving_part_is_applied_before_the_joint_motion(hinge_meter):
    # delta = 3 moves the swing to (33, 0), which is 23 from the axis. A quarter turn puts it at
    # (10, 23), 12 from the post: a gap of 8. Turning first and shifting after would give
    # (13, 20), a gap of 11.30.
    got = hinge_meter.measure(90.0, 3.0)
    assert got.distance_mm == pytest.approx(8.0, abs=TOLERANCE_MM)
    assert got.point_on_first_mm[:2] == pytest.approx((10.0, 25.0), abs=1e-6)
    assert got.point_on_second_mm[:2] == pytest.approx((10.0, 33.0), abs=1e-6)


def test_the_unturned_hinge_matches_the_distance_between_the_centres(hinge_meter):
    got = hinge_meter.measure(0.0, 0.0)
    assert got.distance_mm == pytest.approx(math.hypot(20.0, 35.0) - 4.0, abs=TOLERANCE_MM)


def test_a_pose_that_is_refused_never_reaches_the_child(hinge_meter):
    hinge_meter.measure(0.0, 0.0)  # make sure the child is up
    generation = hinge_meter.supervisor.generation
    queries = hinge_meter.supervisor.stats.queries
    for q, delta in ((90.0001, 0.0), (-90.5, 0.0), (0.0, 5.0001), (0.0, -6.0), (math.nan, 0.0)):
        with pytest.raises(pose.PoseError):
            hinge_meter.measure(q, delta)
    with pytest.raises(pose.PoseError):
        hinge_meter.measure(True, 0.0)
    with pytest.raises(pose.PoseError):
        hinge_meter.measure(0.0, math.inf)
    assert hinge_meter.supervisor.generation == generation
    assert hinge_meter.supervisor.stats.queries == queries, "a refused pose was sent to the child"


def test_a_refused_pose_starts_no_process(no_stray_children):
    with measure.PoseMeter(hinge_assembly(), limits=LIMITS) as meter:
        with pytest.raises(pose.PoseError, match="q"):
            meter.measure(120.0, 0.0)
        with pytest.raises(pose.PoseError, match="delta"):
            meter.measure(0.0, 9.0)
        assert meter.supervisor.generation == 0
        assert meter.supervisor.pid is None


def test_the_default_deadline_of_a_query_is_ten_seconds(hinge_meter):
    assert hinge_meter.supervisor.limits.deadline_s == 10.0
    assert measure.PoseMeter(hinge_assembly()).supervisor.limits.deadline_s == 10.0


# --- the parent holds no CAD object ------------------------------------------------------------


def cad_objects() -> int:
    gc.collect()
    return sum(1 for item in gc.get_objects() if isinstance(item, Shape))


def test_the_parent_places_and_measures_nothing(monkeypatch, no_stray_children):
    assembly = hinge_assembly()
    before = cad_objects()

    def refuse(*_args, **_kwargs):
        raise AssertionError("the parent process touched the kernel")

    monkeypatch.setattr(native, "measure_distance", refuse)
    monkeypatch.setattr(fixture, "location_of", refuse)
    monkeypatch.setattr(Shape, "moved", refuse)
    got = measure.measure(assembly, 90.0, 3.0, limits=LIMITS)
    assert got.distance_mm == pytest.approx(8.0, abs=TOLERANCE_MM)
    assert got.parts == ("swing", "post")
    assert cad_objects() == before, "a query left a CAD object in the parent process"


# --- overlap and inclusion ---------------------------------------------------------------------
#
# A ring (radius 5) stands at the origin and a slug (radius 0.5, z from 3 to 5) slides toward it
# along -X from x = 20. The slug centre is at x = 20 - q.


def slug_assembly() -> t.Assembly:
    return t.Assembly(
        id="slug",
        parts={"ring": cylinder(5.0, 8.0), "slug": cylinder(0.5, 2.0, x=20.0, z=3.0)},
        joint=t.JointSpec(
            id="slide",
            kind="prismatic",
            fixed_part="ring",
            moving_part="slug",
            axis=(-1.0, 0.0, 0.0),
            origin_mm=(0.0, 0.0, 0.0),
            range=(0.0, 30.0),
        ),
        deviation=t.DeviationSpec(
            id="ring_shift", part="ring", direction=(0.0, 1.0, 0.0), range_mm=(-1.0, 1.0)
        ),
        requirement=t.RequirementSpec(
            id="clearance", type="minimum_clearance", parts=("slug", "ring"), minimum_mm=1.5
        ),
        source="test solids",
    )


@pytest.fixture(scope="module")
def slug_meter():
    yield from module_meter(slug_assembly())


def test_a_gap_is_reported_with_no_overlap(slug_meter):
    far = slug_meter.measure(0.0, 0.0)  # centre at 20: 20 - 0.5 - 5
    assert (far.distance_mm, far.overlap) == (pytest.approx(14.5, abs=TOLERANCE_MM), False)
    near = slug_meter.measure(14.0, 0.0)  # centre at 6: 6 - 0.5 - 5
    assert (near.distance_mm, near.overlap) == (pytest.approx(0.5, abs=TOLERANCE_MM), False)


def test_an_overlap_reports_distance_zero_and_the_flag(slug_meter):
    straddling = slug_meter.measure(15.0, 0.0)  # centre at 5: the slug crosses the ring wall
    assert (straddling.distance_mm, straddling.overlap) == (0.0, True)


def test_a_solid_inside_another_reports_distance_zero_and_the_flag(slug_meter):
    inside = slug_meter.measure(20.0, 0.0)  # centre at 0: the slug lies inside the ring
    assert (inside.distance_mm, inside.overlap) == (0.0, True)


def test_a_deviation_moves_the_ring_in_the_kernel(slug_meter):
    # The ring moves 1 mm along +Y, so at q = 14 the slug at (6, 0) is sqrt(36 + 1) from its axis.
    got = slug_meter.measure(14.0, 1.0)
    assert got.distance_mm == pytest.approx(math.hypot(6.0, 1.0) - 0.5 - 5.0, abs=TOLERANCE_MM)


# --- an invalid or missing solid ---------------------------------------------------------------


def broken_assembly(*, broken: str) -> t.Assembly:
    invalid = Solid.make_cylinder(0.0, 8.0, Plane.XY)  # the kernel itself calls this invalid
    parts = {"swing": cylinder(2.0, 8.0, x=30.0), "post": cylinder(2.0, 8.0, x=10.0, y=35.0)}
    parts[broken] = invalid
    built = hinge_assembly()
    return t.Assembly(
        id="broken",
        parts=parts,
        joint=built.joint,
        deviation=built.deviation,
        requirement=built.requirement,
        source="test solids",
    )


@pytest.mark.parametrize("broken", ["swing", "post"])
def test_a_part_with_an_invalid_solid_is_refused(broken, no_stray_children):
    assert Solid.make_cylinder(0.0, 8.0, Plane.XY).is_valid is False, "positive control"
    with pytest.raises(NativeQueryError) as info:
        measure.measure(broken_assembly(broken=broken), 0.0, 0.0, limits=LIMITS)
    assert info.value.reason_code == "invalid_shape"


def test_a_part_that_is_not_a_cad_solid_is_refused_before_a_process_starts(no_stray_children):
    built = hinge_assembly()
    assembly = t.Assembly(
        id="not_solids",
        parts={"swing": object(), "post": cylinder(2.0, 8.0)},
        joint=built.joint,
        deviation=built.deviation,
        requirement=built.requirement,
        source="test solids",
    )
    with pytest.raises(NativeQueryError) as info:
        measure.PoseMeter(assembly, limits=LIMITS)
    assert info.value.reason_code == "invalid_shape"


def test_an_empty_part_is_refused_before_a_process_starts(no_stray_children):
    built = hinge_assembly()
    assembly = t.Assembly(
        id="empty",
        parts={"swing": Compound([]), "post": cylinder(2.0, 8.0)},
        joint=built.joint,
        deviation=built.deviation,
        requirement=built.requirement,
        source="test solids",
    )
    with pytest.raises(NativeQueryError) as info:
        measure.PoseMeter(assembly, limits=LIMITS)
    assert info.value.reason_code == "empty_shape"


def test_a_child_that_cannot_read_its_solids_says_so_on_every_query(no_stray_children):
    target = functools.partial(measure._serve, b"not a brep", b"not a brep", None)
    instance = measure._PoseWorker(limits=LIMITS, target=target)
    try:
        for _ in range(2):
            with pytest.raises(NativeQueryError) as info:
                instance.query(motion.Transform.identity(), motion.Transform.identity())
            assert info.value.reason_code == "empty_shape"
        assert instance.generation == 1, "an honest error reply keeps the child"
    finally:
        instance.close()


MALFORMED = {
    "six numbers": [0.0] * 6,
    "not a unit quaternion": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 2.0],
    "a bool": [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, True],
}


def test_a_malformed_placement_is_refused_by_the_child(monkeypatch, no_stray_children):
    with measure.PoseMeter(hinge_assembly(), limits=LIMITS) as meter:
        for label, encoded in MALFORMED.items():
            monkeypatch.setattr(measure, "_encode", lambda _transform, value=encoded: value)
            with pytest.raises(NativeQueryError) as info:
                meter.measure(0.0, 0.0)
            assert info.value.reason_code == "worker_invalid_request", label
            assert meter.supervisor.generation == 1, f"{label}: an honest error keeps the child"


def test_something_that_is_not_an_assembly_is_refused():
    with pytest.raises(pose.PoseError, match="assembly"):
        measure.PoseMeter(object())  # type: ignore[arg-type]


# --- a hang, a failing step and recovery in the real child -------------------------------------


def test_a_hang_is_killed_a_failing_step_is_reported_and_the_next_query_recovers(
    tmp_path, no_stray_children
):
    flag = tmp_path / "fault"
    limits = worker.WorkerLimits(
        startup_timeout_s=180.0, deadline_s=1.0, terminate_grace_s=1.0, kill_wait_s=2.0
    )
    step = functools.partial(injected.step_follows_the_flag_file, str(flag))
    with measure.PoseMeter(hinge_assembly(), limits=limits, before_query=step) as meter:
        assert meter.measure(90.0, 0.0).distance_mm == pytest.approx(11.0, abs=TOLERANCE_MM)
        pid = meter.supervisor.pid
        assert pid is not None and os.path.exists(f"/proc/{pid}"), "positive control"

        flag.write_text("hang")
        started = time.monotonic()
        with pytest.raises(NativeQueryError) as info:
            meter.measure(90.0, 0.0)
        elapsed = time.monotonic() - started
        assert info.value.reason_code == "worker_timeout"
        assert elapsed < 8.0, f"a deadline of 1 s took {elapsed:.1f} s"
        assert meter.supervisor.pid is None
        assert not os.path.exists(f"/proc/{pid}"), "the hung child is still in the process table"

        flag.write_text("raise")
        with pytest.raises(NativeQueryError) as info:
            meter.measure(90.0, 0.0)
        assert info.value.reason_code == "worker_exception"
        assert "the injected step failed" in info.value.detail
        assert meter.supervisor.generation == 2, "the query after a timeout starts a fresh child"
        second_pid = meter.supervisor.pid
        assert second_pid not in (None, pid)
        with pytest.raises(NativeQueryError):
            meter.measure(90.0, 0.0)
        assert meter.supervisor.generation == 2, "an honest error reply keeps the child"
        assert meter.supervisor.pid == second_pid

        flag.unlink()
        again = meter.measure(90.0, 0.0)
        assert again.distance_mm == pytest.approx(11.0, abs=TOLERANCE_MM)
        assert meter.supervisor.generation == 2
