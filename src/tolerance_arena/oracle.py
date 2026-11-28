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


def reference_clearance_mm(q_deg: float, delta_mm: float, nominal_radius_mm: float = 46.0) -> float:
    """Surface-to-surface gap in mm between pin and obstacle, from first principles."""
    values = (q_deg, delta_mm, nominal_radius_mm)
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
    q = math.radians(q_deg)
    r = nominal_radius_mm + delta_mm
    return (
        math.hypot(
            PIN_ORBIT_RADIUS_MM * math.cos(q) - r * math.cos(OBSTACLE_ANGLE_RAD),
            PIN_ORBIT_RADIUS_MM * math.sin(q) - r * math.sin(OBSTACLE_ANGLE_RAD),
        )
        - CYLINDER_RADII_SUM_MM
    )
