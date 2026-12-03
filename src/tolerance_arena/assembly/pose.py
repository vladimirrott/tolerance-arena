# SPDX-License-Identifier: EUPL-1.2
"""Where each part of an assembly sits for a joint coordinate ``q`` and a deviation ``delta``.

The rule is the one stated in ``assembly/types.py``. A deviation moves the named part by ``delta``
along its direction in the world frame of the nominal assembly. A part that is not the moving part
is placed with its deviation only. The moving part is placed with its deviation first and the joint
motion second: a revolute joint rotates it by ``q`` degrees about the axis through ``origin_mm``, a
prismatic joint translates it by ``q`` mm along the axis.

A ``q`` or a ``delta`` outside its declared range, a value that is not a plain finite number and a
part that is not in the assembly are refused with ``PoseError``. Nothing is clamped. This module
builds no geometry and loads no CAD library: it returns ``motion.Transform`` values.
"""

from __future__ import annotations

import math

from tolerance_arena import motion
from tolerance_arena.assembly.types import Assembly, AssemblyError


class PoseError(AssemblyError):
    """A pose is outside the declared ranges, is not a plain finite number or names no part."""


def _coordinate(label: str, value: object, bounds: tuple[float, float]) -> float:
    """``value`` as a float inside ``bounds``, or ``PoseError``. A bool is not a number here."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PoseError(f"{label} must be a number, got {value!r}")
    try:
        number = float(value)
    except OverflowError as exc:
        raise PoseError(f"{label} is too large to be a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise PoseError(f"{label} must be finite, got {value!r}")
    low, high = bounds
    if not low <= number <= high:
        raise PoseError(f"{label} {number} lies outside its range [{low}, {high}]")
    return number


def _assembly(value: object) -> Assembly:
    if not isinstance(value, Assembly):
        raise PoseError(f"assembly must be an Assembly, got {type(value).__name__}")
    return value


def _joint_motion(assembly: Assembly, q: float) -> motion.Transform:
    joint = assembly.joint
    if joint.kind == "prismatic":
        ax, ay, az = joint.axis
        return motion.translation(q * ax, q * ay, q * az)
    ox, oy, oz = joint.origin_mm
    about_origin = motion.rotation_about_axis(joint.axis, q)
    return (
        motion.translation(ox, oy, oz)
        .compose(about_origin)
        .compose(motion.translation(-ox, -oy, -oz))
    )


def _deviation_shift(assembly: Assembly, delta: float) -> motion.Transform:
    dx, dy, dz = assembly.deviation.direction
    return motion.translation(delta * dx, delta * dy, delta * dz)


def _place(assembly: Assembly, part: str, q: float, delta: float) -> motion.Transform:
    placed = motion.Transform.identity()
    if part == assembly.joint.moving_part:
        placed = _joint_motion(assembly, q)
    if part == assembly.deviation.part:
        placed = placed.compose(_deviation_shift(assembly, delta))
    return placed


def place(assembly: Assembly, part: str, q: float, delta: float) -> motion.Transform:
    """The transform that carries ``part`` from its nominal pose to the pose ``(q, delta)``.

    ``q`` is degrees for a revolute joint and millimetres for a prismatic one. ``delta`` is
    millimetres. Both are refused outside the range the assembly declares.
    """
    built = _assembly(assembly)
    if not isinstance(part, str) or part not in built.parts:
        raise PoseError(f"part {part!r} is not a part of assembly {built.id!r}")
    q_value = _coordinate("q", q, built.joint.range)
    delta_value = _coordinate("delta", delta, built.deviation.range_mm)
    return _place(built, part, q_value, delta_value)


def placements(assembly: Assembly, q: float, delta: float) -> dict[str, motion.Transform]:
    """The transform of every part of ``assembly`` at the pose ``(q, delta)``."""
    built = _assembly(assembly)
    q_value = _coordinate("q", q, built.joint.range)
    delta_value = _coordinate("delta", delta, built.deviation.range_mm)
    return {part: _place(built, part, q_value, delta_value) for part in built.parts}
