# SPDX-License-Identifier: EUPL-1.2
"""Direct OCCT minimum-distance query (ADR-003: narrow OCP access).

build123d's ``Shape.distance_to`` returns ``Value()`` without checking ``IsDone()``, so it cannot
report a failed query. This adapter checks completion, solution count and plausibility, and raises
``NativeQueryError`` with a machine-readable reason code for every failure. Callers must treat that
error as an indeterminate engineering result, never as a pass and never as a cue to use the oracle.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from build123d import Shape
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.Extrema import Extrema_ExtFlag

Point = tuple[float, float, float]


class NativeQueryError(Exception):
    """The kernel did not return a usable distance."""

    def __init__(self, reason_code: str, detail: str = "") -> None:
        super().__init__(f"{reason_code}: {detail}" if detail else reason_code)
        self.reason_code = reason_code
        self.detail = detail


@dataclass(frozen=True)
class NativeMeasurement:
    """A completed minimum-distance query between two shapes."""

    distance_mm: float
    point_on_first_mm: Point
    point_on_second_mm: Point
    inner_solution: bool  # OCCT inclusion flag: one shape may lie inside the other
    solution_count: int


def _xyz(point: object) -> Point:
    xyz = (float(point.X()), float(point.Y()), float(point.Z()))  # type: ignore[attr-defined]
    if not all(math.isfinite(v) for v in xyz):
        raise NativeQueryError("kernel_non_finite", f"witness point {xyz}")
    return xyz


def measure_distance(first: Shape, second: Shape) -> NativeMeasurement:
    """Minimum B-rep distance between ``first`` and ``second``, or ``NativeQueryError``."""
    for label, shape in (("first", first), ("second", second)):
        if shape is None or not shape:
            raise NativeQueryError("empty_shape", f"{label} shape is empty")
    try:
        kernel = BRepExtrema_DistShapeShape()
        kernel.LoadS1(first.wrapped)
        kernel.LoadS2(second.wrapped)
        kernel.SetFlag(Extrema_ExtFlag.Extrema_ExtFlag_MIN)
        performed = kernel.Perform()
        done = kernel.IsDone()
        count = kernel.NbSolution() if done else 0
        value = kernel.Value() if done and count >= 1 else math.nan
        first_point = kernel.PointOnShape1(1) if done and count >= 1 else None
        second_point = kernel.PointOnShape2(1) if done and count >= 1 else None
        inner = bool(kernel.InnerSolution()) if done and count >= 1 else False
    except NativeQueryError:
        raise
    except Exception as exc:  # the binding raises assorted native exception types
        raise NativeQueryError("kernel_exception", f"{type(exc).__name__}: {exc}") from exc
    if performed is False or not done:
        raise NativeQueryError("kernel_not_done", "IsDone() is false")
    if count < 1:
        raise NativeQueryError("kernel_no_solution", f"NbSolution() = {count}")
    if not math.isfinite(value):
        raise NativeQueryError("kernel_non_finite", f"Value() = {value}")
    if value < 0.0:
        raise NativeQueryError("kernel_negative_distance", f"Value() = {value}")
    return NativeMeasurement(
        distance_mm=float(value),
        point_on_first_mm=_xyz(first_point),
        point_on_second_mm=_xyz(second_point),
        inner_solution=inner,
        solution_count=int(count),
    )
