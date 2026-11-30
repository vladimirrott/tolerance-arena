# SPDX-License-Identifier: EUPL-1.2
"""Stand-in kernel answers for tests that inject ``measure``. No CAD library is loaded."""

from __future__ import annotations

from tolerance_arena.kernel_types import NativeMeasurement
from tolerance_arena.oracle import reference_clearance_mm


def measurement(gap_mm: float, *, inner: bool = False) -> NativeMeasurement:
    """A completed query that reports ``gap_mm`` between witness points on the x axis."""
    return NativeMeasurement(gap_mm, (0.0, 0.0, 0.0), (gap_mm, 0.0, 0.0), inner, 1)


def perfect_kernel(scenario) -> NativeMeasurement:
    """A kernel that always returns the analytic gap. It is used only through injection."""
    return measurement(reference_clearance_mm(scenario.angle_deg, scenario.offset_mm))
