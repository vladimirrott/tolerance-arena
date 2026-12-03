# SPDX-License-Identifier: EUPL-1.2
"""Fixed and revolute transforms, nested frames and kinematic-tree validation (MV-01, MV-02).

These tests need no CAD kernel. Geometry is exercised in ``tests/test_variation_native.py``.
"""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tolerance_arena import motion
from tolerance_arena.motion import (
    FixedJoint,
    KinematicTree,
    MotionError,
    RevoluteJoint,
    Transform,
    rotation_about_axis,
    translation,
)


def close(a, b, tol=1e-9):
    return math.isclose(a, b, rel_tol=0.0, abs_tol=tol)


def point_close(got, want, tol=1e-9):
    assert len(got) == len(want)
    for axis, (g, w) in enumerate(zip(got, want, strict=True)):
        assert close(g, w, tol), f"axis {axis}: {got} != {want}"


# --- transforms -------------------------------------------------------------------------------


def test_identity_leaves_a_point_unchanged():
    assert Transform.identity().apply_point((1.0, -2.0, 3.5)) == (1.0, -2.0, 3.5)


def test_translation_moves_a_point():
    assert translation(1.0, 2.0, 3.0).apply_point((1.0, 0.0, 0.0)) == (2.0, 2.0, 3.0)


def test_rotation_about_z_uses_the_right_hand_rule():
    turned = rotation_about_axis((0.0, 0.0, 1.0), 90.0)
    point_close(turned.apply_point((1.0, 0.0, 0.0)), (0.0, 1.0, 0.0))


def test_compose_applies_the_child_first():
    turned = rotation_about_axis((0.0, 0.0, 1.0), 90.0)
    shift = translation(1.0, 2.0, 3.0)
    point_close(turned.compose(shift).apply_point((1.0, 0.0, 0.0)), (-2.0, 2.0, 3.0))
    point_close(shift.compose(turned).apply_point((1.0, 0.0, 0.0)), (1.0, 3.0, 3.0))


def test_inverse_undoes_a_transform():
    transform = translation(10.0, -4.0, 2.0).compose(rotation_about_axis((0.0, 0.0, 1.0), 37.0))
    point = (3.0, 5.0, -1.0)
    point_close(transform.inverse().apply_point(transform.apply_point(point)), point)


@settings(max_examples=100, deadline=None)
@given(
    axis=st.lists(st.floats(-1.0, 1.0), min_size=3, max_size=3),
    angle=st.floats(-720.0, 720.0),
    shift=st.tuples(st.floats(-100.0, 100.0), st.floats(-100.0, 100.0), st.floats(-100.0, 100.0)),
)
def test_property_inverse_round_trips_any_finite_rigid_transform(axis, angle, shift):
    if math.hypot(*axis) < 1e-6:
        return
    unit = tuple(component / math.hypot(*axis) for component in axis)
    transform = translation(*shift).compose(rotation_about_axis(unit, angle))
    point = (1.5, -2.5, 0.25)
    point_close(transform.inverse().apply_point(transform.apply_point(point)), point)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"translation_mm": (0.0, 0.0)},
        {"translation_mm": (0.0, 0.0, math.nan)},
        {"translation_mm": (0.0, 0.0, True)},
        {"rotation_xyzw": (0.0, 0.0, 0.0, 0.0)},
        {"rotation_xyzw": (0.0, 0.0, 0.0, 2.0)},
        {"rotation_xyzw": (0.0, 0.0, 0.0, math.inf)},
        {"rotation_xyzw": (0.0, 0.0, 0.0, False)},
    ],
)
def test_bad_transforms_are_rejected(kwargs):
    with pytest.raises(MotionError):
        Transform(**kwargs)


@pytest.mark.parametrize("axis", [(0.0, 0.0, 0.0), (0.0, 0.0, 2.0), (math.nan, 0.0, 1.0)])
def test_rotation_needs_a_unit_axis(axis):
    with pytest.raises(MotionError):
        rotation_about_axis(axis, 10.0)


@pytest.mark.parametrize("angle", [math.nan, math.inf, True, "45"])
def test_rotation_rejects_a_non_finite_or_non_numeric_angle(angle):
    with pytest.raises(MotionError):
        rotation_about_axis((0.0, 0.0, 1.0), angle)


# --- the fixture tree --------------------------------------------------------------------------


def fixture_tree(world=None):
    return KinematicTree(
        [
            RevoluteJoint(
                "arm_hinge",
                "base",
                "pin",
                axis=(0.0, 0.0, 1.0),
                limits_deg=(0.0, 90.0),
            ),
            FixedJoint(
                "obstacle_mount",
                "base",
                "obstacle",
                translation(46.0 / math.sqrt(2.0), 46.0 / math.sqrt(2.0), 0.0),
            ),
        ],
        world=world,
        occurrences=("base", "pin", "obstacle"),
    )


def test_revolute_pose_places_the_pin_in_the_child_frame():
    poses = fixture_tree().pose({"arm_hinge": 45.0})
    point_close(poses["pin"].apply_point((40.0, 0.0, 4.0)), (28.2842712475, 28.2842712475, 4.0))
    point_close(poses["obstacle"].apply_point((0.0, 0.0, 4.0)), (32.5269119346, 32.5269119346, 4.0))
    assert poses["base"] == Transform.identity()


def test_a_nested_world_transform_moves_both_occurrences():
    world = translation(100.0, -50.0, 25.0).compose(rotation_about_axis((0.0, 0.0, 1.0), 30.0))
    poses = fixture_tree(world).pose({"arm_hinge": 45.0})
    pin = poses["pin"].apply_point((40.0, 0.0, 4.0))
    obstacle = poses["obstacle"].apply_point((0.0, 0.0, 4.0))
    point_close(pin, world.apply_point((28.2842712475, 28.2842712475, 4.0)))
    point_close(obstacle, world.apply_point((32.5269119346, 32.5269119346, 4.0)))
    assert close(
        math.dist(pin, obstacle),
        math.dist((28.2842712475, 28.2842712475, 4.0), (32.5269119346, 32.5269119346, 4.0)),
    )


def test_fixed_transform_override_realizes_a_declared_offset():
    moved = translation(44.8 / math.sqrt(2.0), 44.8 / math.sqrt(2.0), 0.0)
    poses = fixture_tree().pose({"arm_hinge": 45.0}, fixed_transforms={"obstacle_mount": moved})
    assert poses["obstacle"] == moved


def test_revolute_limits_are_inclusive_and_never_clamped():
    tree = fixture_tree()
    assert tree.pose({"arm_hinge": 0.0})["pin"] == Transform.identity()
    assert tree.pose({"arm_hinge": 90.0})["pin"] != Transform.identity()
    with pytest.raises(MotionError):
        tree.pose({"arm_hinge": 90.001})
    with pytest.raises(MotionError):
        tree.pose({"arm_hinge": -0.001})


@pytest.mark.parametrize(
    "positions",
    [
        {},
        {"arm_hinge": 45.0, "obstacle_mount": 0.0},
        {"arm_hinge": 45.0, "unknown": 1.0},
        {"arm_hinge": True},
        {"arm_hinge": "45"},
        {"arm_hinge": math.nan},
    ],
)
def test_bad_pose_inputs_are_rejected(positions):
    with pytest.raises(MotionError):
        fixture_tree().pose(positions)


@pytest.mark.parametrize(
    "fixed",
    [
        {"unknown": Transform.identity()},
        {"arm_hinge": Transform.identity()},
        {"obstacle_mount": "identity"},
    ],
)
def test_bad_fixed_overrides_are_rejected(fixed):
    with pytest.raises(MotionError):
        fixture_tree().pose({"arm_hinge": 45.0}, fixed_transforms=fixed)


# --- chain validation --------------------------------------------------------------------------


def test_a_closed_chain_is_rejected():
    joints = [
        FixedJoint("base_to_arm", "base", "arm", Transform.identity()),
        FixedJoint("arm_to_base", "arm", "base", Transform.identity()),
    ]
    with pytest.raises(MotionError, match="closed"):
        KinematicTree(joints, occurrences=("base", "arm"))


def test_a_child_with_two_parents_is_a_closed_chain():
    joints = [
        FixedJoint("one", "base", "pin", Transform.identity()),
        FixedJoint("two", "other", "pin", Transform.identity()),
    ]
    with pytest.raises(MotionError, match="has parents"):
        KinematicTree(joints, occurrences=("base", "other", "pin"))


def test_an_unknown_parent_or_child_is_rejected():
    with pytest.raises(MotionError, match="unknown"):
        KinematicTree(
            [FixedJoint("j", "ghost", "pin", Transform.identity())],
            occurrences=("base", "pin"),
        )
    with pytest.raises(MotionError, match="unknown"):
        KinematicTree(
            [FixedJoint("j", "base", "ghost", Transform.identity())],
            occurrences=("base", "pin"),
        )


def test_duplicate_joint_ids_and_self_parents_are_rejected():
    with pytest.raises(MotionError, match="duplicate"):
        KinematicTree(
            [
                FixedJoint("same", "base", "pin", Transform.identity()),
                FixedJoint("same", "base", "obstacle", Transform.identity()),
            ],
            occurrences=("base", "pin", "obstacle"),
        )
    with pytest.raises(MotionError, match="itself"):
        KinematicTree(
            [FixedJoint("self", "base", "base", Transform.identity())],
            occurrences=("base",),
        )


def test_an_unsupported_joint_kind_is_rejected():
    joint = motion.Joint("slider", "prismatic", "base", "pin")
    with pytest.raises(MotionError, match="unsupported"):
        KinematicTree([joint], occurrences=("base", "pin"))


def test_non_unit_joint_frames_and_reversed_limits_are_rejected():
    with pytest.raises(MotionError):
        RevoluteJoint(
            "arm_hinge",
            "base",
            "pin",
            parent_frame=Transform(rotation_xyzw=(0.0, 0.0, 0.0, 2.0)),
            axis=(0.0, 0.0, 1.0),
            limits_deg=(0.0, 90.0),
        )
    with pytest.raises(MotionError, match="reversed"):
        RevoluteJoint("arm_hinge", "base", "pin", limits_deg=(90.0, 0.0))
    with pytest.raises(MotionError):
        RevoluteJoint("arm_hinge", "base", "pin", axis=(0.0, 0.0, 0.0))


def test_an_empty_tree_is_rejected():
    with pytest.raises(MotionError):
        KinematicTree([], occurrences=("base",))


# --- guard-level mutation coverage (issue 15) -------------------------------------------------


def tree_joint(joint_id="hinge", parent="base", child="pin"):
    return RevoluteJoint(joint_id, parent, child, limits_deg=(-180.0, 180.0))


def test_transform_vectors_must_be_non_text_iterables():
    with pytest.raises(MotionError, match="finite numbers"):
        Transform(translation_mm=3)


def test_transform_vectors_must_have_the_declared_length():
    with pytest.raises(MotionError, match="4 finite numbers"):
        Transform(rotation_xyzw=(0.0, 0.0, 1.0))
    with pytest.raises(MotionError, match="3 finite numbers"):
        Transform(translation_mm=(1.0, 2.0))


def test_compose_refuses_a_non_transform_child():
    with pytest.raises(MotionError, match="child"):
        Transform().compose(object())


@pytest.mark.parametrize("field", ["id", "parent", "child"])
@pytest.mark.parametrize("value", ["", 3, None])
def test_joint_identity_fields_are_non_empty_strings(field, value):
    values = {"id": "joint", "parent": "base", "child": "pin", field: value}
    with pytest.raises(MotionError, match=field):
        motion.Joint(kind="fixed", transform=Transform(), **values)


def test_joint_kind_and_fixed_transform_are_typed():
    with pytest.raises(MotionError, match="kind"):
        motion.Joint(id="joint", kind=3, parent="base", child="pin")
    with pytest.raises(MotionError, match="fixed transform"):
        FixedJoint("joint", "base", "pin", object())


def test_revolute_joint_refuses_non_transform_frames():
    with pytest.raises(MotionError, match="frames"):
        RevoluteJoint("joint", "base", "pin", parent_frame=object())
    with pytest.raises(MotionError, match="frames"):
        RevoluteJoint("joint", "base", "pin", child_frame=object())


def test_revolute_joint_limits_need_a_non_text_pair():
    with pytest.raises(MotionError, match="limits_deg"):
        RevoluteJoint("joint", "base", "pin", limits_deg="0,90")
    with pytest.raises(MotionError, match="limits_deg"):
        RevoluteJoint("joint", "base", "pin", limits_deg=3)
    with pytest.raises(MotionError, match="limits_deg"):
        RevoluteJoint("joint", "base", "pin", limits_deg=(0.0, 45.0, 90.0))


def test_revolute_joint_axis_must_be_an_iterable():
    with pytest.raises(MotionError, match="axis"):
        RevoluteJoint("joint", "base", "pin", axis=3)


def test_kinematic_tree_construction_guards():
    with pytest.raises(MotionError, match="at least one joint"):
        KinematicTree([])
    with pytest.raises(MotionError, match="world"):
        KinematicTree([tree_joint()], world=object())
    with pytest.raises(MotionError, match="root"):
        KinematicTree([tree_joint()], root="")
    with pytest.raises(MotionError, match="must be a Joint"):
        KinematicTree([object()])


def test_kinematic_tree_occurrences_are_non_empty_strings_and_contain_the_root():
    with pytest.raises(MotionError, match="occurrences"):
        KinematicTree([tree_joint()], occurrences=["base", "pin", ""])
    with pytest.raises(MotionError, match="root"):
        KinematicTree([tree_joint()], occurrences=["pin"])


def test_kinematic_tree_refuses_the_root_as_a_child():
    joint = FixedJoint("bad", "link", "base", Transform())
    with pytest.raises(MotionError, match="root"):
        KinematicTree([joint])


def test_kinematic_tree_refuses_a_disconnected_joint():
    joints = [tree_joint(), FixedJoint("orphan", "link", "tool", Transform())]
    with pytest.raises(MotionError, match="cannot be reached"):
        KinematicTree(joints)


def test_pose_requires_a_mapping_of_joint_positions():
    tree = KinematicTree([tree_joint()])
    with pytest.raises(MotionError, match="mapping"):
        tree.pose([])


def test_fixed_transform_overrides_must_be_a_mapping():
    tree = KinematicTree([FixedJoint("fixed", "base", "pin", Transform())])
    with pytest.raises(MotionError, match="mapping"):
        tree.pose({}, fixed_transforms=[])


def test_each_fixed_transform_override_must_be_a_transform():
    tree = KinematicTree([FixedJoint("fixed", "base", "pin", Transform())])
    with pytest.raises(MotionError, match="fixed transform 'fixed' must be a Transform"):
        tree.pose({}, fixed_transforms={"fixed": object()})
