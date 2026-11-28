# SPDX-License-Identifier: EUPL-1.2
"""Kernel-free types shared by the adapter, the verifier and the worker supervisor.

Nothing here imports build123d or OCP. A process that only supervises a CAD worker can use these
types without loading the kernel (spec section 7.2: the kernel loads inside the worker).
"""

from __future__ import annotations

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
