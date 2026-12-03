# SPDX-License-Identifier: EUPL-1.2
"""Closed-form distances for the assembly families, computed without the kernel.

This module imports only ``math`` and ``collections.abc``, so no geometry package can leak into
it. Each family function returns the gap in millimetres between its two parts, the number the
kernel must reproduce. Every geometry here is planar: the solids of a family share one z interval,
so the minimum distance between them is the planar distance between their outlines.

Frame, the same as ``assembly.types``: right-handed, +Z up, millimetres, degrees at the boundary.
The joint origin is the world origin in every family. A revolute joint turns the moving part
counter-clockwise about +Z by ``q`` degrees, a prismatic joint slides it by ``q`` mm along +X. The
deviation moves the fixed part and is applied before the joint motion of the moving part.

A distance is never negative: parts that touch, overlap or contain one another are at distance 0.
A value that is not a finite number, and a parameter that is missing, is refused.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

Point = tuple[float, float]
Polygon = tuple[Point, ...]


class ReferenceInputError(ValueError):
    """A reference was called with a missing parameter or a value that is not a finite number."""


def _number(label: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ReferenceInputError(f"{label} must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ReferenceInputError(f"{label} must be finite, got {value!r}")
    return number


def _parameter(params: Mapping[str, float], name: str) -> float:
    if name not in params:
        raise ReferenceInputError(f"parameter {name} is missing")
    return _number(name, params[name])


def point_box_distance_mm(
    point: Point, x_range: tuple[float, float], y_range: tuple[float, float]
) -> float:
    """Distance from ``point`` to the closed box ``x_range`` by ``y_range``, 0 inside or on it."""
    dx = max(x_range[0] - point[0], 0.0, point[0] - x_range[1])
    dy = max(y_range[0] - point[1], 0.0, point[1] - y_range[1])
    return math.hypot(dx, dy)


def point_segment_distance_mm(point: Point, start: Point, end: Point) -> float:
    """Distance from ``point`` to the segment from ``start`` to ``end``."""
    ex, ey = end[0] - start[0], end[1] - start[1]
    length_squared = ex * ex + ey * ey
    if length_squared == 0.0:
        return math.hypot(point[0] - start[0], point[1] - start[1])
    along = ((point[0] - start[0]) * ex + (point[1] - start[1]) * ey) / length_squared
    along = min(1.0, max(0.0, along))
    return math.hypot(point[0] - (start[0] + along * ex), point[1] - (start[1] + along * ey))


def _turn(a: Point, b: Point, c: Point) -> float:
    """Twice the signed area of the triangle a, b, c: positive when c lies left of a to b."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _cross(p1: Point, p2: Point, p3: Point, p4: Point) -> bool:
    """Whether the segments p1 to p2 and p3 to p4 cross at a point inside both of them.

    A segment that touches another at an end, or lies along it, is not a crossing here: its end
    is at distance 0 from the other segment, which ``segment_distance_mm`` finds without this.
    """
    return (
        _turn(p3, p4, p1) * _turn(p3, p4, p2) < 0.0 and _turn(p1, p2, p3) * _turn(p1, p2, p4) < 0.0
    )


def segment_distance_mm(a_start: Point, a_end: Point, b_start: Point, b_end: Point) -> float:
    """Distance between two segments: 0 when they cross, touch or overlap."""
    if _cross(a_start, a_end, b_start, b_end):
        return 0.0
    return min(
        point_segment_distance_mm(a_start, b_start, b_end),
        point_segment_distance_mm(a_end, b_start, b_end),
        point_segment_distance_mm(b_start, a_start, a_end),
        point_segment_distance_mm(b_end, a_start, a_end),
    )


def rectangle(x_range: tuple[float, float], y_range: tuple[float, float]) -> Polygon:
    """Corners of an axis-aligned rectangle, counter-clockwise from the lower left."""
    (x0, x1), (y0, y1) = x_range, y_range
    return ((x0, y0), (x1, y0), (x1, y1), (x0, y1))


def rotate_point(point: Point, angle_deg: float, about: Point = (0.0, 0.0)) -> Point:
    """``point`` turned counter-clockwise by ``angle_deg`` about ``about``."""
    angle = math.radians(angle_deg)
    cos, sin = math.cos(angle), math.sin(angle)
    x, y = point[0] - about[0], point[1] - about[1]
    return (about[0] + x * cos - y * sin, about[1] + x * sin + y * cos)


def _contains(polygon: Polygon, point: Point) -> bool:
    """Whether ``point`` lies in or on a convex polygon whose corners run counter-clockwise."""
    count = len(polygon)
    return all(_turn(polygon[i], polygon[(i + 1) % count], point) >= 0.0 for i in range(count))


def polygon_distance_mm(first: Polygon, second: Polygon) -> float:
    """Distance between two convex polygons given counter-clockwise: 0 when they meet.

    The outlines give the minimum over every pair of segments. Two outlines that never meet can
    still belong to a polygon inside another, so a corner of each is tested for containment.
    """
    if _contains(first, second[0]) or _contains(second, first[0]):
        return 0.0
    best = math.inf
    for i, a_start in enumerate(first):
        a_end = first[(i + 1) % len(first)]
        for j, b_start in enumerate(second):
            b_end = second[(j + 1) % len(second)]
            best = min(best, segment_distance_mm(a_start, a_end, b_start, b_end))
    return best


def hinged_flap_post_distance_mm(
    params: Mapping[str, float], q_deg: float, delta_mm: float
) -> float:
    """Flap turned ``q_deg`` about the hinge at the origin; the post moved ``delta_mm`` along x.

    The flap spans x from 0 to ``flap_length_mm`` and y within half ``flap_thickness_mm`` of the
    axis before it turns. The post is a cylinder, so its surface gap is the distance from its
    centre to the flap less its radius, and 0 once the centre is inside or the surfaces overlap.
    """
    length = _parameter(params, "flap_length_mm")
    thickness = _parameter(params, "flap_thickness_mm")
    post = (
        _parameter(params, "post_x_mm") + _number("delta_mm", delta_mm),
        _parameter(params, "post_y_mm"),
    )
    radius = _parameter(params, "post_radius_mm")
    local = rotate_point(post, -_number("q_deg", q_deg))
    centre_gap = point_box_distance_mm(local, (0.0, length), (-thickness / 2.0, thickness / 2.0))
    return max(0.0, centre_gap - radius)


def sliding_block_post_distance_mm(
    params: Mapping[str, float], q_mm: float, delta_mm: float
) -> float:
    """Block slid ``q_mm`` along x; the post moved ``delta_mm`` along y.

    The block spans x from 0 to ``block_length_mm`` and y within half ``block_width_mm`` of the
    axis before it slides. Sliding the block by ``q_mm`` is the same as sliding the post back.
    """
    length = _parameter(params, "block_length_mm")
    width = _parameter(params, "block_width_mm")
    post = (
        _parameter(params, "post_x_mm") - _number("q_mm", q_mm),
        _parameter(params, "post_y_mm") + _number("delta_mm", delta_mm),
    )
    radius = _parameter(params, "post_radius_mm")
    centre_gap = point_box_distance_mm(post, (0.0, length), (-width / 2.0, width / 2.0))
    return max(0.0, centre_gap - radius)


def lever_stop_distance_mm(params: Mapping[str, float], q_deg: float, delta_mm: float) -> float:
    """Lever turned ``q_deg`` about the origin; the stop moved ``delta_mm`` along its normal.

    The lever spans x from ``-lever_tail_mm`` to ``lever_length_mm`` and y within half
    ``lever_width_mm`` of the axis before it turns. The stop is centred ``stop_radius_mm`` from the
    pivot toward ``stop_angle_deg``, and its normal points the same way. It extends half
    ``stop_depth_mm`` along the normal and half ``stop_width_mm`` across it.
    """
    tail = _parameter(params, "lever_tail_mm")
    length = _parameter(params, "lever_length_mm")
    width = _parameter(params, "lever_width_mm")
    radius = _parameter(params, "stop_radius_mm")
    depth = _parameter(params, "stop_depth_mm")
    across = _parameter(params, "stop_width_mm")
    angle = math.radians(_parameter(params, "stop_angle_deg"))
    shift = _number("delta_mm", delta_mm)
    q = _number("q_deg", q_deg)
    lever = tuple(
        rotate_point(corner, q)
        for corner in rectangle((-tail, length), (-width / 2.0, width / 2.0))
    )
    normal = (math.cos(angle), math.sin(angle))
    tangent = (-normal[1], normal[0])
    centre = (
        (radius + shift) * normal[0],
        (radius + shift) * normal[1],
    )
    stop = tuple(
        (
            centre[0] + a * depth / 2.0 * normal[0] + b * across / 2.0 * tangent[0],
            centre[1] + a * depth / 2.0 * normal[1] + b * across / 2.0 * tangent[1],
        )
        for a, b in ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0))
    )
    return polygon_distance_mm(lever, stop)
