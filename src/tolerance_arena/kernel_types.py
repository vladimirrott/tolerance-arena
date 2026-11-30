# SPDX-License-Identifier: EUPL-1.2
"""Kernel-free types shared by the adapter, the verifier and the worker supervisor.

Nothing here imports build123d or OCP. A process that only supervises a CAD worker can use these
types without loading the kernel (spec section 7.2: the kernel loads inside the worker).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

Point = tuple[float, float, float]


class NativeQueryError(Exception):
    """The kernel did not return a usable distance."""

    def __init__(self, reason_code: str, detail: str = "") -> None:
        super().__init__(f"{reason_code}: {detail}" if detail else reason_code)
        self.reason_code = reason_code
        self.detail = detail


class FixtureError(Exception):
    """A built solid does not match the fixture definition."""


@dataclass(frozen=True)
class NativeMeasurement:
    """A completed minimum-distance query between two shapes."""

    distance_mm: float
    point_on_first_mm: Point
    point_on_second_mm: Point
    inner_solution: bool  # OCCT inclusion flag: one shape may lie inside the other
    solution_count: int

    def __post_init__(self) -> None:
        """Refuse a value that no completed kernel query can produce."""
        distance = self.distance_mm
        if type(distance) is not float or not math.isfinite(distance) or distance < 0.0:
            raise ValueError(f"distance_mm must be a finite float >= 0, got {distance!r}")
        for name in ("point_on_first_mm", "point_on_second_mm"):
            point = getattr(self, name)
            if (
                not isinstance(point, tuple)
                or len(point) != 3
                or not all(type(c) is float and math.isfinite(c) for c in point)
            ):
                raise ValueError(f"{name} must be a tuple of three finite floats, got {point!r}")
        if type(self.inner_solution) is not bool:
            raise ValueError(f"inner_solution must be a bool, got {self.inner_solution!r}")
        count = self.solution_count
        if type(count) is not int or count < 1:
            raise ValueError(f"solution_count must be an int >= 1, got {count!r}")
