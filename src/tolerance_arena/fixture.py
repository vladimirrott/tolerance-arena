# SPDX-License-Identifier: EUPL-1.2
"""Fixture rotating_pin_v1: the two physical cylinders, built with build123d.

Frame: right-handed, +Z up, millimetres, degrees at this boundary (build123d takes degrees).
The numbers below repeat the fixture definition on purpose. The oracle keeps its own copy, so a
typo in either one shows up as a disagreement between the kernel and the formula.
"""

from __future__ import annotations

import math

from build123d import Location, Plane, Solid
from OCP.gp import gp_Quaternion, gp_Trsf, gp_Vec

from tolerance_arena import bindings, motion
from tolerance_arena.kernel_types import FixtureError
from tolerance_arena.oracle import (
    ANGLE_RANGE_DEG,
    COATING_RANGE_MM,
    OFFSET_RANGE_MM,
    ORBIT_GROWTH_RANGE_MM,
    RADIUS_RANGE_MM,
)

CYLINDER_RADIUS_MM = 2.0
CYLINDER_HEIGHT_MM = 8.0
PIN_ORBIT_RADIUS_MM = 40.0
OBSTACLE_NOMINAL_RADIUS_MM = 46.0
OBSTACLE_ANGLE_DEG = 45.0
PIN_RADIUS_RANGE_MM = (CYLINDER_RADIUS_MM, CYLINDER_RADIUS_MM + COATING_RANGE_MM[1])
ORBIT_RADIUS_RANGE_MM = (
    PIN_ORBIT_RADIUS_MM + ORBIT_GROWTH_RANGE_MM[0],
    PIN_ORBIT_RADIUS_MM + ORBIT_GROWTH_RANGE_MM[1],
)

# Placement and size check of a freshly built solid. Not the kernel-versus-oracle tolerance and
# not the 1.5 mm engineering requirement.
FIXTURE_CHECK_TOLERANCE_MM = 1e-6
VOLUME_RELATIVE_TOLERANCE = 1e-9


def _in_domain(label: str, value: object, bounds: tuple[float, float]) -> float:
    """``value`` as a float inside ``bounds``, or ``FixtureError``: nothing outside is built."""
    low, high = bounds
    if (
        isinstance(value, bool)
        or not isinstance(value, int | float)
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise FixtureError(f"{label} must be a finite number from {low} to {high}, got {value!r}")
    return float(value)


def _cylinder(radius_mm: float = CYLINDER_RADIUS_MM) -> Solid:
    return Solid.make_cylinder(radius_mm, CYLINDER_HEIGHT_MM, Plane.XY)


def location_of(transform: motion.Transform) -> Location:
    """A build123d ``Location`` for a pure ``motion.Transform``. No shape is shared."""
    if not isinstance(transform, motion.Transform):
        raise FixtureError(f"transform must be a motion.Transform, got {type(transform).__name__}")
    x, y, z, w = transform.rotation_xyzw
    trsf = gp_Trsf()
    trsf.SetRotation(gp_Quaternion(x, y, z, w))
    trsf.SetTranslationPart(gp_Vec(*transform.translation_mm))
    return Location(trsf)


def check_cylinder(
    solid: Solid,
    *,
    name: str,
    center_xy: tuple[float, float],
    radius_mm: float = CYLINDER_RADIUS_MM,
    height_mm: float = CYLINDER_HEIGHT_MM,
) -> Solid:
    """Confirm validity, volume, axial interval, width and centre, or raise ``FixtureError``."""
    problems: list[str] = []
    if not solid.is_valid:
        problems.append("solid is not valid")
    expected_volume = math.pi * radius_mm**2 * height_mm
    if not abs(solid.volume - expected_volume) <= VOLUME_RELATIVE_TOLERANCE * expected_volume:
        problems.append(f"volume {solid.volume} != {expected_volume}")
    box = solid.bounding_box()
    centre = solid.center()
    tol = FIXTURE_CHECK_TOLERANCE_MM
    checks = {
        "z min": (box.min.Z, 0.0),
        "z max": (box.max.Z, height_mm),
        "width x": (box.size.X, 2 * radius_mm),
        "width y": (box.size.Y, 2 * radius_mm),
        "centre x": (centre.X, center_xy[0]),
        "centre y": (centre.Y, center_xy[1]),
        "centre z": (centre.Z, height_mm / 2),
    }
    for label, (got, want) in checks.items():
        if not abs(got - want) <= tol:  # a NaN fails this comparison and is reported too
            problems.append(f"{label} {got} != {want}")
    if problems:
        raise FixtureError(f"{name} does not match the fixture: " + "; ".join(problems))
    return solid


def build_pin(
    q_deg: float,
    *,
    orbit_radius_mm: float = PIN_ORBIT_RADIUS_MM,
    radius_mm: float = CYLINDER_RADIUS_MM,
) -> Solid:
    """The moving pin: centre ``orbit_radius_mm`` from the origin, rotated by ``q_deg`` about +Z."""
    q_deg = _in_domain("angle", q_deg, ANGLE_RANGE_DEG)
    orbit_radius_mm = _in_domain("pin orbit radius", orbit_radius_mm, ORBIT_RADIUS_RANGE_MM)
    radius_mm = _in_domain("pin radius", radius_mm, PIN_RADIUS_RANGE_MM)
    transform = motion.rotation_about_axis((0.0, 0.0, 1.0), q_deg).compose(
        motion.translation(orbit_radius_mm, 0.0, 0.0)
    )
    solid = _cylinder(radius_mm).moved(location_of(transform))
    q = math.radians(q_deg)
    centre = (orbit_radius_mm * math.cos(q), orbit_radius_mm * math.sin(q))
    return check_cylinder(
        solid, name="pin", center_xy=centre, radius_mm=radius_mm, height_mm=CYLINDER_HEIGHT_MM
    )


def build_obstacle(
    delta_mm: float,
    nominal_radius_mm: float = OBSTACLE_NOMINAL_RADIUS_MM,
    *,
    radius_mm: float = CYLINDER_RADIUS_MM,
) -> Solid:
    """The fixed obstacle at polar radius ``nominal_radius_mm + delta_mm`` and 45 degrees."""
    delta_mm = _in_domain("offset", delta_mm, OFFSET_RANGE_MM)
    nominal_radius_mm = _in_domain("nominal radius", nominal_radius_mm, RADIUS_RANGE_MM)
    radius_mm = _in_domain("obstacle radius", radius_mm, PIN_RADIUS_RANGE_MM)
    radius = nominal_radius_mm + delta_mm
    angle = math.radians(OBSTACLE_ANGLE_DEG)
    centre = (radius * math.cos(angle), radius * math.sin(angle))
    transform = motion.translation(centre[0], centre[1], 0.0)
    solid = _cylinder(radius_mm).moved(location_of(transform))
    return check_cylinder(
        solid,
        name="obstacle",
        center_xy=centre,
        radius_mm=radius_mm,
        height_mm=CYLINDER_HEIGHT_MM,
    )


def build_realized(realized: bindings.RealizedFixture) -> tuple[Solid, Solid]:
    """Build the pin and obstacle from realized values, checking both before measurement."""
    if not isinstance(realized, bindings.RealizedFixture):
        raise FixtureError(
            f"realized must be a bindings.RealizedFixture, got {type(realized).__name__}"
        )
    pin = _cylinder(realized.pin_radius_mm).moved(location_of(realized.pin_transform))
    pin_center = (
        realized.pin_orbit_radius_mm * math.cos(math.radians(realized.pin_angle_deg)),
        realized.pin_orbit_radius_mm * math.sin(math.radians(realized.pin_angle_deg)),
    )
    check_cylinder(
        pin,
        name="pin",
        center_xy=pin_center,
        radius_mm=realized.pin_radius_mm,
        height_mm=realized.cylinder_height_mm,
    )
    obstacle = _cylinder(realized.obstacle_radius_mm).moved(
        location_of(realized.obstacle_transform)
    )
    obstacle_angle = math.radians(realized.obstacle_angle_deg)
    obstacle_center = (
        realized.obstacle_placement_radius_mm * math.cos(obstacle_angle),
        realized.obstacle_placement_radius_mm * math.sin(obstacle_angle),
    )
    check_cylinder(
        obstacle,
        name="obstacle",
        center_xy=obstacle_center,
        radius_mm=realized.obstacle_radius_mm,
        height_mm=realized.cylinder_height_mm,
    )
    return pin, obstacle
