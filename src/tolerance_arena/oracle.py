# SPDX-License-Identifier: EUPL-1.2
"""Analytic reference clearance for the rotating_pin_v1 fixture.

This module is a test oracle for one fixture and one domain. It imports only ``math`` so that no
geometry or CAD code can leak into it. It never stands in for a native measurement and it cannot
describe overlap or penetration depth.

Frame: right-handed, +Z up, millimetres. The pin centre orbits the origin at 40 mm. The obstacle
centre sits at polar radius ``nominal_radius_mm + delta_mm`` and 45 degrees. Both cylinders have
radius 2 mm and the same z interval, so the planar centre distance minus 4 mm is the surface gap.
"""

from __future__ import annotations

import math

PIN_ORBIT_RADIUS_MM = 40.0
CYLINDER_RADII_SUM_MM = 4.0
OBSTACLE_ANGLE_RAD = math.pi / 4
ANGLE_RANGE_DEG = (0.0, 90.0)
OFFSET_RANGE_MM = (-1.2, 1.2)
RADIUS_RANGE_MM = (46.0, 47.0)
COATING_RANGE_MM = (0.0, 0.2)
ORBIT_GROWTH_RANGE_MM = (-0.15, 0.15)
ANGULAR_PLAY_RANGE_DEG = (-0.5, 0.5)


def reference_clearance_mm(
    q_deg: float,
    delta_mm: float,
    nominal_radius_mm: float = 46.0,
    *,
    coating_mm: float = 0.0,
    orbit_growth_mm: float = 0.0,
    angular_play_deg: float = 0.0,
) -> float:
    """Surface-to-surface gap in mm between pin and obstacle, from first principles.

    ``coating_mm`` adds to both cylinder radii, ``orbit_growth_mm`` to the pin orbit radius and
    ``angular_play_deg`` to the pin angle. Each is a declared bounded contributor; the caller
    never sees a clamped value because an out-of-cap value is refused.
    """
    values = (
        q_deg,
        delta_mm,
        nominal_radius_mm,
        coating_mm,
        orbit_growth_mm,
        angular_play_deg,
    )
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):
        raise ValueError("coordinates must be numeric, not strings or booleans")
    if not all(math.isfinite(v) for v in values):
        raise ValueError("non-finite scenario")
    if not ANGLE_RANGE_DEG[0] <= q_deg <= ANGLE_RANGE_DEG[1]:
        raise ValueError("scenario outside fixture bounds: angle")
    if not OFFSET_RANGE_MM[0] <= delta_mm <= OFFSET_RANGE_MM[1]:
        raise ValueError("scenario outside fixture bounds: offset")
    if not RADIUS_RANGE_MM[0] <= nominal_radius_mm <= RADIUS_RANGE_MM[1]:
        raise ValueError("design outside fixture bounds: nominal radius")
    if not COATING_RANGE_MM[0] <= coating_mm <= COATING_RANGE_MM[1]:
        raise ValueError("scenario outside fixture bounds: coating")
    if not ORBIT_GROWTH_RANGE_MM[0] <= orbit_growth_mm <= ORBIT_GROWTH_RANGE_MM[1]:
        raise ValueError("scenario outside fixture bounds: orbit growth")
    if not ANGULAR_PLAY_RANGE_DEG[0] <= angular_play_deg <= ANGULAR_PLAY_RANGE_DEG[1]:
        raise ValueError("scenario outside fixture bounds: angular play")
    realized_angle = q_deg + angular_play_deg
    if not ANGLE_RANGE_DEG[0] <= realized_angle <= ANGLE_RANGE_DEG[1]:
        raise ValueError("scenario outside fixture bounds: realized angle")
    q = math.radians(realized_angle)
    r = nominal_radius_mm + delta_mm
    orbit = PIN_ORBIT_RADIUS_MM + orbit_growth_mm
    radii_sum = CYLINDER_RADII_SUM_MM + 2.0 * coating_mm
    return (
        math.hypot(
            orbit * math.cos(q) - r * math.cos(OBSTACLE_ANGLE_RAD),
            orbit * math.sin(q) - r * math.sin(OBSTACLE_ANGLE_RAD),
        )
        - radii_sum
    )
