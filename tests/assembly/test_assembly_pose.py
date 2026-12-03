"""Pose rule of the assembly contract: where each part sits for a joint coordinate and a deviation.

Every expected point below is worked out by hand from the placement rule in
``assembly/types.py`` (the deviation first, the joint motion second, the fixed part with its
deviation only). No test here builds a solid or calls the kernel.
"""

from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path

import pytest

from tolerance_arena.assembly import pose
from tolerance_arena.assembly import types as t

PARTS = {"post": object(), "flap": object(), "pad": object()}
SQRT3 = math.sqrt(3.0)


def make(
    *,
    kind="revolute",
    axis=(0.0, 0.0, 1.0),
    origin=(0.0, 0.0, 0.0),
    joint_range=(-180.0, 180.0),
    deviation_part="post",
    direction=(1.0, 0.0, 0.0),
    deviation_range=(-5.0, 5.0),
):
    return t.Assembly(
        id="demo",
        parts=PARTS,
        joint=t.JointSpec(
            id="hinge",
            kind=kind,
            fixed_part="post",
            moving_part="flap",
            axis=axis,
            origin_mm=origin,
            range=joint_range,
        ),
        deviation=t.DeviationSpec(
            id="shift", part=deviation_part, direction=direction, range_mm=deviation_range
        ),
        requirement=t.RequirementSpec(
            id="gap", type="minimum_clearance", parts=("flap", "post"), minimum_mm=1.5
        ),
        source="test",
    )


def moved(assembly, part, q, delta, point):
    return pose.place(assembly, part, q, delta).apply_point(point)


def assert_point(actual, expected):
    assert actual == pytest.approx(expected, abs=1e-9)


# --- revolute motion ---------------------------------------------------------------------------


def test_a_revolute_joint_turns_the_moving_part_about_an_axis_through_the_origin():
    assert_point(moved(make(), "flap", 90.0, 0.0, (10.0, 0.0, 0.0)), (0.0, 10.0, 0.0))


def test_a_revolute_axis_that_misses_the_origin_turns_the_part_about_its_own_line():
    # Axis +Z through (10, 0, 0): the point (20, 0, 0) is 10 mm from it and turns to (10, 10, 0).
    built = make(origin=(10.0, 0.0, 0.0))
    assert_point(moved(built, "flap", 90.0, 0.0, (20.0, 0.0, 0.0)), (10.0, 10.0, 0.0))
    assert_point(moved(built, "flap", 90.0, 0.0, (10.0, 0.0, 7.0)), (10.0, 0.0, 7.0))
    assert_point(moved(built, "flap", 90.0, 0.0, (0.0, 0.0, 0.0)), (10.0, -10.0, 0.0))


def test_a_negative_joint_coordinate_turns_the_other_way():
    built = make(origin=(10.0, 0.0, 0.0))
    assert_point(moved(built, "flap", -90.0, 0.0, (20.0, 0.0, 0.0)), (10.0, -10.0, 0.0))


def test_a_revolute_axis_along_x_through_an_offset_origin():
    # Axis +X through (0, 2, 0): (0, 5, 0) is 3 mm from it in +Y and a right-handed 90 degree turn
    # carries +Y to +Z.
    built = make(axis=(1.0, 0.0, 0.0), origin=(0.0, 2.0, 0.0))
    assert_point(moved(built, "flap", 90.0, 0.0, (0.0, 5.0, 0.0)), (0.0, 2.0, 3.0))


def test_a_revolute_axis_in_no_coordinate_plane():
    # A 120 degree turn about (1, 1, 1) / sqrt(3) permutes the axes: x goes to y.
    axis = (1.0 / SQRT3, 1.0 / SQRT3, 1.0 / SQRT3)
    built = make(axis=axis)
    assert_point(moved(built, "flap", 120.0, 0.0, (1.0, 0.0, 0.0)), (0.0, 1.0, 0.0))
    assert_point(moved(built, "flap", 120.0, 0.0, (0.0, 1.0, 0.0)), (0.0, 0.0, 1.0))


def test_the_zero_pose_leaves_every_part_where_it_is():
    built = make()
    for part in PARTS:
        assert_point(moved(built, part, 0.0, 0.0, (3.0, 4.0, 5.0)), (3.0, 4.0, 5.0))


# --- prismatic motion --------------------------------------------------------------------------


def test_a_prismatic_joint_slides_the_moving_part_along_its_axis():
    built = make(kind="prismatic", axis=(0.6, 0.0, 0.8), joint_range=(-10.0, 10.0))
    assert_point(moved(built, "flap", 5.0, 0.0, (1.0, 1.0, 1.0)), (4.0, 1.0, 5.0))
    assert_point(moved(built, "flap", -5.0, 0.0, (1.0, 1.0, 1.0)), (-2.0, 1.0, -3.0))


def test_a_prismatic_joint_ignores_the_origin_of_the_joint():
    near = make(kind="prismatic", axis=(0.0, 1.0, 0.0), joint_range=(0.0, 10.0))
    far = make(
        kind="prismatic", axis=(0.0, 1.0, 0.0), origin=(100.0, -50.0, 9.0), joint_range=(0.0, 10.0)
    )
    assert_point(moved(near, "flap", 4.0, 0.0, (1.0, 2.0, 3.0)), (1.0, 6.0, 3.0))
    assert_point(moved(far, "flap", 4.0, 0.0, (1.0, 2.0, 3.0)), (1.0, 6.0, 3.0))


# --- the deviation -----------------------------------------------------------------------------


def test_a_deviation_moves_the_named_part_along_an_off_axis_direction():
    built = make(direction=(0.6, 0.0, 0.8), deviation_range=(-5.0, 5.0))
    assert_point(moved(built, "post", 0.0, 2.5, (0.0, 0.0, 0.0)), (1.5, 0.0, 2.0))
    assert_point(moved(built, "post", 0.0, -2.5, (0.0, 0.0, 0.0)), (-1.5, 0.0, -2.0))


def test_the_deviation_direction_is_in_the_world_frame():
    built = make(direction=(0.0, 1.0, 0.0), origin=(10.0, 0.0, 0.0))
    assert_point(moved(built, "post", 90.0, 3.0, (1.0, 1.0, 1.0)), (1.0, 4.0, 1.0))


def test_the_fixed_part_is_placed_with_its_deviation_only():
    built = make(deviation_part="post", direction=(1.0, 0.0, 0.0))
    # q turns the moving part and must not touch the fixed one.
    assert_point(moved(built, "post", 90.0, 2.0, (1.0, 0.0, 0.0)), (3.0, 0.0, 0.0))


def test_a_part_without_a_deviation_stays_where_it_is():
    built = make(deviation_part="post")
    assert_point(moved(built, "pad", 90.0, 2.0, (1.0, 0.0, 0.0)), (1.0, 0.0, 0.0))
    # The moving part carries no deviation when the deviation names another part.
    assert_point(moved(built, "flap", 90.0, 2.0, (1.0, 0.0, 0.0)), (0.0, 1.0, 0.0))


def test_a_deviation_on_the_moving_part_comes_first_and_the_joint_motion_second():
    # (1, 0, 0) shifts to (3, 0, 0), then a quarter turn about +Z gives (0, 3, 0).
    # Turning first would give (0, 1, 0) and then shifting would give (2, 1, 0).
    built = make(deviation_part="flap")
    assert_point(moved(built, "flap", 90.0, 2.0, (1.0, 0.0, 0.0)), (0.0, 3.0, 0.0))


def test_a_deviation_on_the_moving_part_turns_with_an_axis_that_misses_the_origin():
    # (11, 0, 0) shifts to (13, 0, 0), 3 mm from the axis through (10, 0, 0), then turns to
    # (10, 3, 0).
    built = make(deviation_part="flap", origin=(10.0, 0.0, 0.0))
    assert_point(moved(built, "flap", 90.0, 2.0, (11.0, 0.0, 0.0)), (10.0, 3.0, 0.0))


def test_a_deviation_on_a_prismatic_moving_part_adds_to_the_slide():
    built = make(
        kind="prismatic", axis=(0.0, 0.0, 1.0), deviation_part="flap", joint_range=(0.0, 10.0)
    )
    assert_point(moved(built, "flap", 4.0, 1.5, (0.0, 0.0, 0.0)), (1.5, 0.0, 4.0))


def test_the_placements_cover_every_part():
    built = make(deviation_part="flap")
    placed = pose.placements(built, 90.0, 2.0)
    assert set(placed) == set(PARTS)
    assert_point(placed["flap"].apply_point((1.0, 0.0, 0.0)), (0.0, 3.0, 0.0))
    assert_point(placed["post"].apply_point((1.0, 0.0, 0.0)), (1.0, 0.0, 0.0))


# --- refusals ----------------------------------------------------------------------------------


def test_the_ends_of_the_ranges_are_accepted():
    built = make(joint_range=(-30.0, 60.0), deviation_range=(-1.0, 2.0))
    for q, delta in ((-30.0, -1.0), (60.0, 2.0)):
        pose.place(built, "flap", q, delta)


@pytest.mark.parametrize("q", [60.0001, -30.0001, 61.0, -400.0])
def test_a_joint_coordinate_outside_the_range_is_refused_not_clamped(q):
    built = make(joint_range=(-30.0, 60.0))
    with pytest.raises(pose.PoseError, match="q"):
        pose.place(built, "flap", q, 0.0)


@pytest.mark.parametrize("delta", [2.0001, -1.0001, 3.0, -50.0])
def test_a_deviation_outside_the_range_is_refused_not_clamped(delta):
    built = make(deviation_range=(-1.0, 2.0))
    with pytest.raises(pose.PoseError, match="delta"):
        pose.place(built, "flap", 0.0, delta)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_a_non_finite_value_is_refused(bad):
    built = make()
    with pytest.raises(pose.PoseError, match="q must be finite"):
        pose.place(built, "flap", bad, 0.0)
    with pytest.raises(pose.PoseError, match="delta must be finite"):
        pose.place(built, "flap", 0.0, bad)


@pytest.mark.parametrize("bad", [True, False, "1.0", None, (1.0,), 10**400])
def test_a_value_that_is_not_a_plain_number_is_refused(bad):
    built = make()
    with pytest.raises(pose.PoseError, match="q"):
        pose.place(built, "flap", bad, 0.0)
    with pytest.raises(pose.PoseError, match="delta"):
        pose.place(built, "flap", 0.0, bad)


def test_an_integer_coordinate_is_a_number():
    assert_point(moved(make(), "flap", 90, 0, (1.0, 0.0, 0.0)), (0.0, 1.0, 0.0))


@pytest.mark.parametrize("name", ["ghost", "", None, 3, ["flap"]])
def test_an_unknown_part_is_refused(name):
    with pytest.raises(pose.PoseError, match="part"):
        pose.place(make(), name, 0.0, 0.0)


def test_something_that_is_not_an_assembly_is_refused():
    with pytest.raises(pose.PoseError, match="assembly"):
        pose.place(object(), "flap", 0.0, 0.0)  # type: ignore[arg-type]
    with pytest.raises(pose.PoseError, match="assembly"):
        pose.placements(None, 0.0, 0.0)  # type: ignore[arg-type]


def test_a_pose_error_is_an_assembly_error():
    assert issubclass(pose.PoseError, t.AssemblyError)


def test_placing_parts_loads_no_cad_library():
    source = Path(pose.__file__).resolve().parents[2]
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(source)!r})\n"
        "import tolerance_arena.assembly.pose\n"
        "import tolerance_arena.assembly.measure\n"
        "loaded = sorted(m for m in sys.modules if m.split('.')[0] in ('build123d', 'OCP'))\n"
        "assert not loaded, loaded\n"
    )
    done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
