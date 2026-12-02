# SPDX-License-Identifier: EUPL-1.2
"""Explicit fixed and revolute transforms and a validated kinematic tree (issue 8).

A transform maps child coordinates into parent coordinates: ``parent.compose(child)`` applies
``child`` first. A revolute joint places its child by
``parent_frame * rotation(axis, q) * inverse(child_frame)``. Joint motion is relative to the
declared joint frame, never an inferred world origin.

This module imports only ``math``. It builds no geometry and loads no CAD library.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

Vector3 = tuple[float, float, float]
Quaternion = tuple[float, float, float, float]
Matrix3 = tuple[Vector3, Vector3, Vector3]


class MotionError(ValueError):
    """A transform, joint or kinematic tree is invalid or unsupported."""


def _number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise MotionError(f"{label} must be a finite number, got {value!r}")
    return float(value)


def _vector(value: object, length: int, label: str) -> tuple[float, ...]:
    if isinstance(value, str) or not isinstance(value, Iterable):
        raise MotionError(f"{label} must be {length} finite numbers, got {value!r}")
    items = tuple(value)
    if len(items) != length:
        raise MotionError(f"{label} must be {length} finite numbers, got {value!r}")
    return tuple(_number(item, label) for item in items)


def _unit_vector(value: object, label: str) -> Vector3:
    items = _vector(value, 3, label)
    vector = (items[0], items[1], items[2])
    norm = math.sqrt(sum(component * component for component in vector))
    if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=1e-9):
        raise MotionError(f"{label} must be a unit vector, norm {norm}")
    return vector


@dataclass(frozen=True)
class Transform:
    """A rigid transform: rotation by a unit quaternion, then translation, in mm."""

    translation_mm: Vector3 = (0.0, 0.0, 0.0)
    rotation_xyzw: Quaternion = (0.0, 0.0, 0.0, 1.0)

    def __post_init__(self) -> None:
        translation = _vector(self.translation_mm, 3, "translation_mm")
        rotation = _vector(self.rotation_xyzw, 4, "rotation_xyzw")
        norm = math.sqrt(sum(component * component for component in rotation))
        if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=1e-9):
            raise MotionError(f"rotation_xyzw must be a unit quaternion, norm {norm}")
        object.__setattr__(self, "translation_mm", (translation[0], translation[1], translation[2]))
        object.__setattr__(
            self, "rotation_xyzw", (rotation[0], rotation[1], rotation[2], rotation[3])
        )

    @staticmethod
    def identity() -> Transform:
        return Transform()

    def rotation_matrix(self) -> Matrix3:
        x, y, z, w = self.rotation_xyzw
        return (
            (1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)),
            (2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)),
            (2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)),
        )

    def apply_point(self, point: object) -> Vector3:
        coords = _vector(point, 3, "point")
        matrix = self.rotation_matrix()
        rotated = tuple(
            sum(matrix[row][column] * coords[column] for column in range(3)) for row in range(3)
        )
        return (
            rotated[0] + self.translation_mm[0],
            rotated[1] + self.translation_mm[1],
            rotated[2] + self.translation_mm[2],
        )

    def compose(self, child: Transform) -> Transform:
        if not isinstance(child, Transform):
            raise MotionError(f"child must be a Transform, got {type(child).__name__}")
        x1, y1, z1, w1 = self.rotation_xyzw
        x2, y2, z2, w2 = child.rotation_xyzw
        rotation = (
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
            w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        )
        child_shift = child.translation_mm
        matrix = self.rotation_matrix()
        rotated_shift = (
            matrix[0][0] * child_shift[0]
            + matrix[0][1] * child_shift[1]
            + matrix[0][2] * child_shift[2],
            matrix[1][0] * child_shift[0]
            + matrix[1][1] * child_shift[1]
            + matrix[1][2] * child_shift[2],
            matrix[2][0] * child_shift[0]
            + matrix[2][1] * child_shift[1]
            + matrix[2][2] * child_shift[2],
        )
        translation = (
            rotated_shift[0] + self.translation_mm[0],
            rotated_shift[1] + self.translation_mm[1],
            rotated_shift[2] + self.translation_mm[2],
        )
        return Transform(translation_mm=translation, rotation_xyzw=rotation)

    def apply_translation_only(self) -> Vector3:
        """The translation part rotated by this transform's rotation."""
        matrix = self.rotation_matrix()
        x, y, z = self.translation_mm
        return (
            matrix[0][0] * x + matrix[0][1] * y + matrix[0][2] * z,
            matrix[1][0] * x + matrix[1][1] * y + matrix[1][2] * z,
            matrix[2][0] * x + matrix[2][1] * y + matrix[2][2] * z,
        )

    def inverse(self) -> Transform:
        x, y, z, w = self.rotation_xyzw
        inverse_rotation = Transform(translation_mm=(0.0, 0.0, 0.0), rotation_xyzw=(-x, -y, -z, w))
        tx, ty, tz = self.translation_mm
        return Transform(
            translation_mm=inverse_rotation.apply_point((-tx, -ty, -tz)),
            rotation_xyzw=inverse_rotation.rotation_xyzw,
        )

    def as_tuple(self) -> tuple[Vector3, Quaternion]:
        return self.translation_mm, self.rotation_xyzw


def translation(x: object, y: object, z: object) -> Transform:
    values = _vector((x, y, z), 3, "translation_mm")
    return Transform(translation_mm=(values[0], values[1], values[2]))


def rotation_about_axis(axis: object, angle_deg: object) -> Transform:
    unit = _unit_vector(axis, "axis")
    angle = _number(angle_deg, "angle_deg")
    half = math.radians(angle) / 2.0
    factor = math.sin(half)
    return Transform(
        rotation_xyzw=(
            unit[0] * factor,
            unit[1] * factor,
            unit[2] * factor,
            math.cos(half),
        )
    )


@dataclass(frozen=True)
class Joint:
    """One fixed or revolute joint. ``transform`` is the fixed joint placement."""

    id: str
    kind: str
    parent: str
    child: str
    transform: Transform = field(default_factory=Transform.identity)
    parent_frame: Transform = field(default_factory=Transform.identity)
    child_frame: Transform = field(default_factory=Transform.identity)
    axis: Vector3 = (0.0, 0.0, 1.0)
    limits_deg: tuple[float, float] = (0.0, 0.0)

    def __post_init__(self) -> None:
        for label, value in (("id", self.id), ("parent", self.parent), ("child", self.child)):
            if not isinstance(value, str) or not value:
                raise MotionError(f"joint {label} must be a non-empty string, got {value!r}")
        if not isinstance(self.kind, str):
            raise MotionError(f"joint kind must be text, got {self.kind!r}")
        if not isinstance(self.transform, Transform):
            raise MotionError("fixed transform must be a Transform")
        if not isinstance(self.parent_frame, Transform) or not isinstance(
            self.child_frame, Transform
        ):
            raise MotionError("joint frames must be Transform instances")
        object.__setattr__(self, "axis", _unit_vector(self.axis, f"joint {self.id!r} axis"))
        limits = _vector(self.limits_deg, 2, f"joint {self.id!r} limits_deg")
        if limits[0] > limits[1]:
            raise MotionError(f"joint {self.id!r} limits_deg are reversed: {limits}")
        object.__setattr__(self, "limits_deg", (limits[0], limits[1]))


def FixedJoint(id: str, parent: str, child: str, transform: Transform) -> Joint:
    return Joint(id=id, kind="fixed", parent=parent, child=child, transform=transform)


def RevoluteJoint(
    id: str,
    parent: str,
    child: str,
    *,
    parent_frame: Transform | None = None,
    child_frame: Transform | None = None,
    axis: object = (0.0, 0.0, 1.0),
    limits_deg: object = (0.0, 0.0),
) -> Joint:
    if isinstance(limits_deg, str) or not isinstance(limits_deg, tuple | list):
        raise MotionError(f"limits_deg must be two numbers, got {limits_deg!r}")
    if len(limits_deg) != 2:
        raise MotionError(f"limits_deg must be two numbers, got {limits_deg!r}")
    limits = (_number(limits_deg[0], "limits_deg"), _number(limits_deg[1], "limits_deg"))
    if isinstance(axis, str) or not isinstance(axis, Iterable):
        raise MotionError(f"axis must be three numbers, got {axis!r}")
    return Joint(
        id=id,
        kind="revolute",
        parent=parent,
        child=child,
        parent_frame=parent_frame if parent_frame is not None else Transform.identity(),
        child_frame=child_frame if child_frame is not None else Transform.identity(),
        axis=tuple(axis),
        limits_deg=limits,
    )


class KinematicTree:
    """A rooted tree of fixed and revolute joints. Closed chains are refused."""

    def __init__(
        self,
        joints: Iterable[Joint],
        *,
        world: Transform | None = None,
        root: str = "base",
        occurrences: Iterable[str] | None = None,
    ) -> None:
        joint_tuple = tuple(joints)
        if not joint_tuple:
            raise MotionError("a kinematic tree needs at least one joint")
        if world is not None and not isinstance(world, Transform):
            raise MotionError("world must be a Transform")
        if not isinstance(root, str) or not root:
            raise MotionError("root must be a non-empty string")
        self.world = world if world is not None else Transform.identity()
        self.root = root
        self.joints = joint_tuple

        by_id: dict[str, Joint] = {}
        for joint in joint_tuple:
            if not isinstance(joint, Joint):
                raise MotionError(f"joint must be a Joint, got {type(joint).__name__}")
            if joint.id in by_id:
                raise MotionError(f"duplicate joint id {joint.id!r}")
            if joint.kind not in {"fixed", "revolute"}:
                raise MotionError(f"unsupported joint kind {joint.kind!r} on {joint.id!r}")
            if joint.parent == joint.child:
                raise MotionError(f"joint {joint.id!r} connects {joint.parent!r} to itself")
            by_id[joint.id] = joint
        self._by_id = by_id

        if occurrences is None:
            nodes = {root}
            for joint in joint_tuple:
                nodes.update((joint.parent, joint.child))
        else:
            nodes = set(occurrences)
            if not all(isinstance(name, str) and name for name in nodes):
                raise MotionError("occurrences must be non-empty strings")
        if root not in nodes:
            raise MotionError(f"root {root!r} is not an occurrence")
        for joint in joint_tuple:
            for label, name in (("parent", joint.parent), ("child", joint.child)):
                if name not in nodes:
                    raise MotionError(f"joint {joint.id!r} names unknown {label} {name!r}")

        parent_of: dict[str, str] = {}
        children: dict[str, list[Joint]] = {name: [] for name in nodes}
        for joint in joint_tuple:
            if joint.child in parent_of:
                raise MotionError(
                    f"closed chain: {joint.child!r} has parents "
                    f"{parent_of[joint.child]!r} and {joint.parent!r}"
                )
            if joint.child == root:
                raise MotionError(f"closed chain: root {root!r} is also a child")
            parent_of[joint.child] = joint.parent
            children[joint.parent].append(joint)
        self._children = children

        seen: set[str] = set()
        stack = [root]
        while stack:
            node = stack.pop()
            if node in seen:
                raise MotionError(f"closed chain at {node!r}")
            seen.add(node)
            stack.extend(joint.child for joint in children[node])
        if seen != nodes:
            raise MotionError(
                f"closed or disconnected chain: {sorted(nodes - seen)} cannot be reached "
                f"from {root!r}"
            )
        self.occurrences = tuple(sorted(nodes))

    def pose(
        self,
        joint_positions: Mapping[str, object],
        fixed_transforms: Mapping[str, Transform] | None = None,
    ) -> dict[str, Transform]:
        """World transforms for every occurrence, with validated joint positions."""
        if not isinstance(joint_positions, Mapping):
            raise MotionError("joint_positions must be a mapping")
        revolute = {joint.id: joint for joint in self.joints if joint.kind == "revolute"}
        fixed = {joint.id: joint for joint in self.joints if joint.kind == "fixed"}
        if set(joint_positions) != set(revolute):
            missing = sorted(set(revolute) - set(joint_positions))
            extra = sorted(set(joint_positions) - set(revolute))
            raise MotionError(
                f"joint positions must name every revolute joint: missing {missing}, "
                f"unknown or fixed {extra}"
            )
        angles: dict[str, float] = {}
        for joint_id, joint in revolute.items():
            angle = _number(joint_positions[joint_id], f"joint {joint_id!r} angle")
            low, high = joint.limits_deg
            if not low <= angle <= high:
                raise MotionError(
                    f"joint {joint_id!r} angle {angle} is outside its limits [{low}, {high}]"
                )
            angles[joint_id] = angle

        overrides: dict[str, Transform] = {}
        if fixed_transforms is not None:
            if not isinstance(fixed_transforms, Mapping):
                raise MotionError("fixed_transforms must be a mapping")
            for joint_id, transform in fixed_transforms.items():
                if joint_id not in fixed:
                    raise MotionError(
                        f"fixed transform {joint_id!r} names an unknown or revolute joint"
                    )
                if not isinstance(transform, Transform):
                    raise MotionError(f"fixed transform {joint_id!r} must be a Transform")
                overrides[joint_id] = transform

        poses: dict[str, Transform] = {self.root: self.world}
        stack = [self.root]
        while stack:
            parent = stack.pop(0)
            for joint in self._children[parent]:
                if joint.kind == "fixed":
                    relative = overrides.get(joint.id, joint.transform)
                else:
                    relative = joint.parent_frame.compose(
                        rotation_about_axis(joint.axis, angles[joint.id])
                    ).compose(joint.child_frame.inverse())
                poses[joint.child] = poses[parent].compose(relative)
                stack.append(joint.child)
        return poses
